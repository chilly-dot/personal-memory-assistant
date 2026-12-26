"""/api/import/* 批量导入：两种模式。

模式一 · 文档拆条（/import/parse）：
  上传资料文档（简历/荣誉列表/项目文档）→ 抽取文本 → 分块调 LLM 拆条
  → 返回草稿条目（不入库），进度走 SSE 事件（import.stage）

模式二 · 文件存档（/import/files）：
  上传证书/成绩单/毕业证等**原文件** → 保存为附件 → 尽力抽取文本
  （pdf/docx/xlsx/txt 可抽；图片不可抽，用文件名兜底）→ LLM 生成档案草稿

最后统一 POST /import/commit 确认入库（同类别标题去重）。
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
from contextlib import nullcontext
from uuid import uuid4

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator

from ..events.bus import bus
from ..llm.client import llm_client
from ..ai_governance import BudgetExceeded, CURRENT, task_scope
from ..llm.prompts import FILE_MEMORY_PROMPT, IMPORT_PARSE_PROMPT
from ..ocr import is_image
from ..memory import semantic_memory
from ..memory.schema import CATEGORIES, MAX_ATTACHMENTS, Attachment, MemoryItem
from .attachments import save_upload_stream, canonicalize_attachments


log = logging.getLogger(__name__)
router = APIRouter()

# LLM 拆条分块大小：太长容易丢细节，太短拆不出上下文
CHUNK_CHARS = 2600
MAX_CHUNKS = 30  # 上限保护，超出截断
MAX_FILES_PER_REQUEST = 20
MAX_PARSE_BYTES = 30 * 1024 * 1024
MAX_ARCHIVE_EXTRACT_BYTES = 20 * 1024 * 1024  # 仅控制识别成本，不限制原件大小

VALID_CATEGORIES = set(CATEGORIES)


# ----------------------------------------------------------------------------
# 文本抽取（按文件名字节内容，两种模式共用）
# ----------------------------------------------------------------------------
def _extract_text_bytes(name: str, raw: bytes) -> str:
    """从文件字节内容抽取文本；图片等二进制文件返回空串（调用方用文件名兜底）。"""
    low = (name or "").lower()

    if low.endswith((".txt", ".md", ".markdown")):
        return raw.decode("utf-8", errors="replace")

    if low.endswith(".docx"):
        try:
            from docx import Document
        except ImportError as e:
            raise HTTPException(500, "服务器缺少 python-docx，无法解析 Word 文档") from e
        doc = Document(io.BytesIO(raw))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        return "\n".join(parts)

    if low.endswith(".pdf"):
        try:
            from pypdf import PdfReader
        except ImportError as e:
            raise HTTPException(500, "服务器缺少 pypdf，无法解析 PDF") from e
        reader = PdfReader(io.BytesIO(raw))
        pages = []
        for page in reader.pages:
            t = (page.extract_text() or "").strip()
            if t:
                pages.append(t)
        return "\n".join(pages)

    if low.endswith((".xlsx", ".xlsm")):
        try:
            from openpyxl import load_workbook
        except ImportError as e:
            raise HTTPException(500, "服务器缺少 openpyxl，无法解析 Excel") from e
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        lines = []
        for ws in wb.worksheets:
            lines.append(f"## 工作表：{ws.title}")
            for row in ws.iter_rows(values_only=True):
                cells = ["" if v is None else str(v) for v in row]
                if any(c.strip() for c in cells):
                    lines.append(" | ".join(cells).strip())
        return "\n".join(lines)

    if low.endswith(".csv"):
        text = raw.decode("utf-8-sig", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))
        return "\n".join(" | ".join(r) for r in rows if any(c.strip() for c in r))

    return ""


async def _extract_text(file: UploadFile) -> str:
    raw = await file.read(MAX_PARSE_BYTES + 1)
    if not raw:
        raise HTTPException(400, "空文件")
    if len(raw) > MAX_PARSE_BYTES:
        raise HTTPException(413, "文件超过 30MB 限制")
    try:
        return _extract_text_bytes(file.filename or "", raw)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, '文件内容损坏或格式与扩展名不符，请重新导出后上传') from exc


def _chunk(text: str) -> list[str]:
    """按段落边界分块。"""
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) <= CHUNK_CHARS:
        return [text] if text else []
    paras = text.split("\n")
    chunks: list[str] = []
    buf = ""
    for p in paras:
        if len(p) > CHUNK_CHARS:
            if buf.strip():
                chunks.append(buf.strip())
                buf = ''
            for start in range(0, len(p), CHUNK_CHARS):
                chunks.append(p[start:start+CHUNK_CHARS])
            continue
        if len(buf) + len(p) + 1 > CHUNK_CHARS and buf:
            chunks.append(buf.strip())
            buf = p
        else:
            buf = f"{buf}\n{p}" if buf else p
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


async def _parse_chunk(chunk: str, index: int) -> list[dict]:
    """调 LLM 拆一个块，返回草稿列表。"""
    await bus.publish({
        "type": "import.stage",
        "memory_type": None, "storage_tier": None,
        "summary": f"📥 AI 拆条中 · 第 {index + 1} 块",
        "data": {"stage": "llm", "chunk": index},
    })
    raw = await llm_client.chat(
        [{"role": "user", "content": IMPORT_PARSE_PROMPT.format(text=chunk)}],
        temperature=0.1, max_tokens=2000,
    )
    m = re.search(r"\[.*\]", raw, re.S)
    if not m:
        return []
    try:
        entries = json.loads(m.group(0))
    except json.JSONDecodeError:
        log.warning("import chunk %d returned invalid json", index)
        return []
    drafts = []
    for f in entries if isinstance(entries, list) else []:
        if not isinstance(f, dict):
            continue
        text = (f.get("text") or "").strip()
        if not text:
            continue
        cat = f.get("category", "other")
        drafts.append({
            "category": cat if cat in VALID_CATEGORIES else "other",
            "title": (f.get("title") or "").strip(),
            "text": text,
            "event_time": (f.get("event_time") or "").strip(),
            "tags": [str(t) for t in (f.get("tags") or []) if str(t).strip()][:6],
        })
    return drafts


# ----------------------------------------------------------------------------
# API
# ----------------------------------------------------------------------------
@router.post("/import/parse")
async def import_parse(file: UploadFile):
    """上传文档 → 文本 → 分块 AI 拆条 → 返回草稿（未入库）。"""
    name = file.filename or "document"
    await bus.publish({
        "type": "import.stage",
        "memory_type": None, "storage_tier": None,
        "summary": f"📥 开始解析 {name}",
        "data": {"stage": "parse", "filename": name},
    })
    text = await _extract_text(file)
    if len(text.strip()) < 10:
        raise HTTPException(400, "未能从文件中提取到有效文本（扫描版 PDF 暂不支持）")

    all_chunks = _chunk(text)
    chunks = all_chunks[:MAX_CHUNKS]
    if not chunks:
        raise HTTPException(400, "文档内容为空")

    drafts: list[dict] = []
    failed_chunks: list[int] = []
    for i, chunk in enumerate(chunks):
        try:
            drafts.extend(await _parse_chunk(chunk, i))
        except Exception as e:
            failed_chunks.append(i)
            log.warning("import chunk %d failed: %s", i, e)
            await bus.publish({
                "type": "error",
                "memory_type": None, "storage_tier": None,
                "summary": f"第 {i + 1} 块拆条失败：{e}",
                "data": {"stage": "llm", "chunk": i},
            })

    await bus.publish({
        "type": "import.stage",
        "memory_type": None, "storage_tier": None,
        "summary": f"📥 拆条完成 · {len(drafts)} 条草稿",
        "data": {"stage": "done", "drafts": len(drafts), "chunks": len(chunks)},
    })
    warnings = []
    if len(all_chunks) > MAX_CHUNKS:
        warnings.append(f'文档共{len(all_chunks)}块，本次仅处理前{MAX_CHUNKS}块；剩余内容未导入，请拆分后继续上传。')
    if failed_chunks:
        warnings.append(f'{len(failed_chunks)}块模型解析失败，草稿不完整，请检查配置并重试相应内容。')
    return {"filename": name, "chunks": len(chunks), "drafts": drafts,
            'total_chunks':len(all_chunks),'truncated':len(all_chunks)>MAX_CHUNKS,
            'failed_chunks':failed_chunks,'warnings':warnings}


# ----------------------------------------------------------------------------
# 模式二：文件存档（证书 / 成绩单 / 毕业证等原文件直接导入）
# ----------------------------------------------------------------------------
async def _file_draft(filename: str, raw: bytes, att: dict) -> dict:
    """为一份原文件生成档案草稿：能抽文本就喂给 LLM，抽不到就用文件名兜底。"""
    try:
        extracted = _extract_text_bytes(filename, raw).strip()[:3000]
    except Exception as e:
        # 损坏 / 加密 / 不支持的文件：存档不受影响，只是没有文本可参考
        log.warning("text extraction failed for %s: %s", filename, e)
        extracted = ""

    budget_exhausted = False
    # 图片：走视觉模型 OCR 识别证书/文档内容
    if is_image(filename) and not extracted:
        try:
            from ..ocr import ocr_image
            ocr = await ocr_image(raw)
            if ocr:
                # Reuse this already-paid OCR result for future photo searches.
                # OCR document dates never become photo capture dates.
                if att.get('resource_id'):
                    try:
                        from .. import file_resources as resources,file_metadata as annotations
                        row=resources.get(att['resource_id'])
                        with annotations.LOCK.instance():
                            value=annotations.index_local(row)
                            value.update(title=ocr['title'][:80],visual_description=ocr['text'][:1200],
                                         tags=ocr['tags'][:8],description_source='vision_model',content_sha256=row.get('sha256'))
                            annotations.write(row,value)
                        att.update(resources.public(row))
                    except (ValueError,OSError):
                        log.warning('OCR search index pending; original retained')
                await bus.publish({
                    "type": "import.stage",
                    "memory_type": None, "storage_tier": None,
                    "summary": f"🪄 视觉识别完成 · {filename}",
                    "data": {"stage": "ocr", "filename": filename},
                })
                parts = [f"{ocr['title']}"] if ocr["title"] else []
                if ocr["text"]:
                    parts.append(ocr["text"])
                draft = {
                    "category": ocr["category"] if ocr["category"] in VALID_CATEGORIES else "other",
                    "title": ocr["title"] or filename,
                    "text": "　".join(parts) + "（原文件已存档，可在记忆库查看）",
                    "event_time": ocr["event_time"],
                    "tags": ocr["tags"],
                }
                draft["attachments"] = [att]
                draft["_extracted_chars"] = len(extracted)
                return draft
        except BudgetExceeded:
            budget_exhausted = True
        except Exception as e:
            log.warning("OCR 草稿生成失败，回退文件名启发式: %s", e)

    await bus.publish({
        "type": "import.stage",
        "memory_type": None, "storage_tier": None,
        "summary": f"🗂 文件存档识别中 · {filename}",
        "data": {"stage": "file", "filename": filename},
    })

    prompt = FILE_MEMORY_PROMPT.format(
        filename=filename,
        text=extracted if extracted else "（无法从文件中提取文本，仅能根据文件名判断）",
    )
    draft = None
    try:
        if budget_exhausted:
            raise BudgetExceeded('图片识别预算已停止')
        raw_json = await llm_client.chat(
            [{"role": "user", "content": prompt}],
            temperature=0.1, max_tokens=400,
        )
        m = re.search(r"\{.*\}", raw_json, re.S)
        if m:
            obj = json.loads(m.group(0))
            cat = obj.get("category", "other")
            draft = {
                "category": cat if cat in VALID_CATEGORIES else "other",
                "title": (obj.get("title") or "").strip(),
                "text": (obj.get("text") or "").strip(),
                "event_time": (obj.get("event_time") or "").strip(),
                "tags": [str(t) for t in (obj.get("tags") or []) if str(t).strip()][:6],
            }
    except BudgetExceeded:
        budget_exhausted = True
    except Exception as e:
        log.warning("file draft LLM failed for %s: %s", filename, e)

    if draft is None or not draft["text"]:
        # LLM 不可用 / 解析失败 → 确定性兜底：文件名即标题
        from pathlib import Path as _P
        stem = _P(filename).stem or filename
        kind = "原文件存档"
        draft = {
            "category": "other",
            "title": stem,
            "text": f"存档文件「{filename}」。（导入时未填写描述，建议补一句：这是什么文件、何时获得，便于日后检索）",
            "event_time": "",
            "tags": [],
        }
        # 常见文件名关键词 → 类别/标签的轻量启发
        kw_cat = [
            (("证书", "奖状", "获奖", "奖学金", "奖"), "honor"),
            (("成绩单", "毕业", "学位", "学籍", "录取"), "info"),
            (("合同", "offer", "实习", "工作证明", "离职"), "work"),
            (("项目", "软著", "专利"), "project"),
            (("资格", "等级", "技能", "雅思", "托福", "四六级"), "skill"),
        ]
        for kws, c in kw_cat:
            if any(k in filename for k in kws):
                draft["category"] = c
                draft["tags"] = [kind]
                break

    draft["attachments"] = [att]
    draft["_extracted_chars"] = len(extracted)
    if budget_exhausted:
        draft['_warnings'] = ['AI识别因预算限制停止；原文件已保留，当前仅按文件名生成草稿，请手动补充内容。']
    return draft


@router.post("/import/files")
async def import_files(files: list[UploadFile] = File(...)):
    """文件存档模式：上传原文件 → 保存附件 → AI 生成档案草稿（未入库）。"""
    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(400, f"单次最多 {MAX_FILES_PER_REQUEST} 个文件")

    # One HTTP batch shares one budget; an existing Agent budget must not be reset.
    scope = nullcontext() if CURRENT.get() else task_scope({'id': 'import-' + uuid4().hex})
    with scope:
        return await _import_files(files)


async def _import_files(files):
    drafts: list[dict] = []
    for f in files:
        filename = f.filename or "file"
        try:
            att = await save_upload_stream(f)
        except HTTPException as exc:
            if exc.status_code == 400:
                continue
            raise
        raw = b""
        if att["size"] <= MAX_ARCHIVE_EXTRACT_BYTES:
            await f.seek(0)
            raw = await f.read()
        try:
            drafts.append(await _file_draft(filename, raw, att))
        except Exception as e:
            log.warning("file draft failed for %s: %s", filename, e)

    await bus.publish({
        "type": "import.stage",
        "memory_type": None, "storage_tier": None,
        "summary": f"🗂 文件存档完成 · {len(drafts)} 份草稿",
        "data": {"stage": "done", "drafts": len(drafts)},
    })
    warnings = list(dict.fromkeys(w for draft in drafts for w in draft.get('_warnings', [])))
    return {"count": len(drafts), "drafts": drafts, "warnings": warnings}


class ImportCommitRequest(BaseModel):
    items: list[dict] = Field(max_length=200)

    @field_validator('items')
    @classmethod
    def valid_fields(cls, items):
        for item in items:
            for name in ('text','title','category','event_time','filename'):
                if item.get(name) is not None and not isinstance(item[name],str):
                    raise ValueError(f'{name}必须是文本')
            if item.get('tags') is not None and (not isinstance(item['tags'],list) or
                    any(not isinstance(tag,str) for tag in item['tags'])):
                raise ValueError('tags必须是文本数组')
            if item.get('attachments') is not None and not isinstance(item['attachments'],list):
                raise ValueError('attachments必须是数组')
        return items


@router.post("/import/commit")
async def import_commit(req: ImportCommitRequest):
    """确认入库：草稿 → semantic/long（同类别标题去重）。"""
    if any(len(item.get("attachments") or []) > MAX_ATTACHMENTS for item in req.items[:200]):
        raise HTTPException(422, f"每条记忆最多添加 {MAX_ATTACHMENTS} 个文件")
    # Validate the entire batch before writing, including account ownership.
    validated_attachments=[]
    for item in req.items:
        try:
            validated_attachments.append(canonicalize_attachments([
                Attachment.model_validate(a) for a in (item.get('attachments') or [])]))
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc
    saved, skipped = [], 0
    for f, atts in zip(req.items,validated_attachments):
        text = (f.get("text") or "").strip()
        if not text:
            continue
        cat = f.get("category", "other")
        cat = cat if cat in VALID_CATEGORIES else "other"
        title = (f.get("title") or "").strip()
        dup = await semantic_memory.find_similar_existing(cat, title or text)
        if dup:
            skipped += 1
            continue
        # 文件存档草稿自带附件元数据
        item = MemoryItem(
            memory_type="semantic",
            storage_tier="long",
            text=text,
            category=cat,
            tags=[str(t) for t in (f.get("tags") or []) if str(t).strip()][:6],
            event_time=(f.get("event_time") or "").strip() or None,
            attachments=atts,
            metadata={"title": title, "source": "import", "import_file": f.get("filename", "")},
        )
        saved.append((await semantic_memory.write(item)).model_dump())
    return {"saved": len(saved), "skipped_duplicates": skipped, "items": saved}

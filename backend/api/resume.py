"""AI 简历子应用后端（resume-app，Vue 3 构建产物托管在 /resume/）。

- 数据持久化：GET/PUT /api/resume/data → data/resume_data.json，
  备份体系中属于第五类 `resumes`（见 api/backup.py）。
- AI 通道：POST /api/resume/ai/chat → 转发到设置里已配置的 OpenAI 兼容模型，
  SSE 流式透传；子应用不接触 API Key，也不再使用任何外部反代。
- 记忆初稿：GET /api/resume/memory-draft → 把 semantic 档案按类别映射为
  简历板块草稿；项目/工作描述会经 LLM 改写成第一人称动作句（失败退回原文）。
- 模板库：data/resume_templates/ 存导入的自定义模板（通用渲染器配置），
  来源可以是模板包 ZIP，也可以是他人完整简历（PDF/Word/txt → AI 推测样式配置）。
- 结构化项目：/project/structure、/draft/structure，事实依据核对后分项建议。
- 导出：/export/docx 生成 Word；/export/pdf 使用本机浏览器生成可搜索文字的专业简历。

数据格式校验从宽（子应用负责结构），后端只保证：合法 JSON、原子写盘、不炸接口。
"""
from __future__ import annotations

import io
import asyncio
import json
import logging
import re
import shutil
import subprocess
import zipfile
from datetime import datetime
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from ..config import DATA_DIR, config
from ..llm.client import llm_client
from ..llm.prompts import RESUME_FIRST_PERSON_PROMPT, RESUME_TEMPLATE_CONFIG_PROMPT

log = logging.getLogger(__name__)
router = APIRouter(prefix="/resume")

RESUME_FILE = "resume_data.json"      # 旧版单文件（迁移源，迁移后改名 .migrated 保留）
RESUMES_DIR = "resumes"                # 多简历目录：resumes/<id>.json = {"name", "state"}
_MAX_RESUME_BYTES = 4 * 1024 * 1024  # 简历 JSON 上限，远超正常体积，防失控写入
_MAX_UPLOAD_BYTES = 30 * 1024 * 1024  # 模板包/简历文件上传上限（与文档拆条一致）

_THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)


def _resumes_dir():
    return DATA_DIR / RESUMES_DIR


def _resume_file(rid: str):
    root = _resumes_dir().resolve()
    p = (root / f"{rid}.json").resolve()
    if p.parent != root:
        raise HTTPException(400, "简历 ID 无效")
    return p


def _new_rid() -> str:
    return f"r-{uuid4().hex[:8]}"


def _atomic_write_json(path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _read_resume_file(p) -> dict:
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        log.warning("简历文件读取失败 %s: %s", p.name, e)
        raise HTTPException(500, f"简历文件损坏（{p.stem}），可从备份恢复")
    if not isinstance(raw, dict) or "state" not in raw:
        raw = {"name": "未命名简历", "state": raw}  # 兼容把 state 直接当文件的旧写法
    if not isinstance(raw.get("state"), dict):
        raw["state"] = {}
    return raw


def _migrate_legacy_once() -> None:
    """旧版 data/resume_data.json → 多简历目录（只在 resumes/ 为空时执行一次）。"""
    legacy = DATA_DIR / RESUME_FILE
    d = _resumes_dir()
    if not legacy.exists():
        return
    if d.exists() and any(x.suffix == ".json" for x in d.iterdir()):
        return
    try:
        state = json.loads(legacy.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("旧简历不是 JSON 对象")
    except Exception:
        log.warning("旧简历文件无法解析，跳过多简历迁移")
        return
    _atomic_write_json(d / f"{_new_rid()}.json", {"name": "我的简历", "state": state})
    legacy.replace(legacy.with_suffix(".json.migrated"))
    log.info("旧简历已迁移到多简历体系（原文件保留为 resume_data.json.migrated）")


def _list_resumes() -> list[dict]:
    _migrate_legacy_once()
    d = _resumes_dir()
    items: list[dict] = []
    if d.exists():
        for p in sorted(d.glob("*.json")):
            try:
                raw = _read_resume_file(p)
                name = str(raw.get("name") or "未命名简历")
            except HTTPException:
                name = "（损坏，待恢复）"
            items.append({"id": p.stem, "name": name, "updated_at": int(p.stat().st_mtime)})
    return items


def _ensure_one_resume() -> None:
    """全新安装：多简历目录为空时创建第一份空简历。"""
    if not _list_resumes():
        _atomic_write_json(_resumes_dir() / f"{_new_rid()}.json",
                           {"name": "我的简历", "state": {}})


def _clean_name(name, fallback: str = "未命名简历") -> str:
    s = str(name or "").strip()[:20]
    return s or fallback


# ---------------------------------------------------------------------------
# 简历数据持久化（多简历）
# ---------------------------------------------------------------------------
class ResumeDataIn(BaseModel):
    data: dict
    id: str | None = None   # 缺省时写第一份（兼容旧调用）
    name: str | None = None


class ResumeCreateIn(BaseModel):
    name: str = "未命名简历"


class ResumeRenameIn(BaseModel):
    id: str
    name: str


@router.get("/list")
async def list_resumes():
    return {"resumes": _list_resumes()}


@router.post("/create")
async def create_resume(payload: ResumeCreateIn):
    rid = _new_rid()
    _atomic_write_json(_resumes_dir() / f"{rid}.json",
                       {"name": _clean_name(payload.name), "state": {}})
    return {"ok": True, "id": rid, "name": _clean_name(payload.name)}


@router.post("/rename")
async def rename_resume(payload: ResumeRenameIn):
    p = _resume_file(payload.id)
    if not p.exists():
        raise HTTPException(404, "目标简历不存在")
    raw = _read_resume_file(p)
    raw["name"] = _clean_name(payload.name)
    _atomic_write_json(p, raw)
    return {"ok": True, "id": payload.id, "name": raw["name"]}


@router.delete("/resumes/{rid}")
async def delete_resume(rid: str):
    p = _resume_file(rid)
    if not p.exists():
        raise HTTPException(404, "目标简历不存在")
    if len([x for x in _list_resumes()]) <= 1:
        raise HTTPException(400, "至少保留一份简历，不能删除最后一份")
    p.unlink()
    return {"ok": True}


@router.get("/data")
async def get_resume_data(id: str | None = None):
    _ensure_one_resume()
    items = _list_resumes()
    target = next((x for x in items if x["id"] == id), None) or items[0]
    raw = _read_resume_file(_resume_file(target["id"]))
    return {"id": target["id"], "name": raw.get("name"), "data": raw["state"],
            "updated_at": target["updated_at"], "resumes": items}


@router.put("/data")
async def put_resume_data(payload: ResumeDataIn):
    raw = json.dumps(payload.data, ensure_ascii=False)
    if len(raw.encode("utf-8")) > _MAX_RESUME_BYTES:
        raise HTTPException(413, "简历数据过大（>4MB），请检查导入的数据文件")
    items = _list_resumes()
    rid = payload.id or (items[0]["id"] if items else None)
    if not rid:
        rid = _new_rid()  # 无任何简历时直接落一份
    elif payload.id and not any(x["id"] == payload.id for x in items):
        raise HTTPException(404, "目标简历不存在")
    existing_name = next((x["name"] for x in items if x["id"] == rid), None)
    _atomic_write_json(_resume_file(rid), {"name": _clean_name(payload.name, existing_name or "未命名简历"),
                                           "state": payload.data})
    return {"ok": True, "id": rid, "updated_at": int(_resume_file(rid).stat().st_mtime)}


# ---------------------------------------------------------------------------
# AI 流式代理（OpenAI 兼容 /chat/completions → SSE 透传）
# ---------------------------------------------------------------------------
class AIChatRequest(BaseModel):
    messages: list[dict]
    stream: bool = True
    # 子应用传来的 model 字段被忽略：统一使用本机设置页配置的模型，密钥不出后端。
    model: str | None = None


def _llm_cfg() -> dict:
    cfg = config.get_llm_cfg()
    return {
        "base_url": (cfg.get("base_url") or "").rstrip("/"),
        "api_key": cfg.get("api_key") or "",
        "model": cfg.get("model") or "deepseek-chat",
    }


def _sse_text_chunk(text: str) -> str:
    """把一段纯文本包装成 OpenAI 兼容的 SSE delta chunk，供子应用 worker 解析。"""
    payload = {"choices": [{"delta": {"content": text}, "finish_reason": None, "index": 0}]}
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _sse_done() -> str:
    return "data: [DONE]\n\n"


@router.post("/ai/chat")
async def ai_chat(req: AIChatRequest):
    cfg = _llm_cfg()
    if not cfg["base_url"] or not cfg["api_key"]:
        hint = "简历 AI 未配置：请到主应用「设置」页填写模型 base_url 与 api_key。"

        async def unconfigured():
            yield _sse_text_chunk(hint)
            yield _sse_done()

        return StreamingResponse(unconfigured(), media_type="text/event-stream")

    headers = {"authorization": f"Bearer {cfg['api_key']}", "content-type": "application/json"}
    body = {
        "model": cfg["model"],
        "messages": req.messages,
        "stream": bool(req.stream),
    }

    if not req.stream:
        # 兜底非流式：走一次性请求，返回 OpenAI 格式 JSON。
        try:
            async with httpx.AsyncClient(timeout=90) as client:
                r = await client.post(f"{cfg['base_url']}/chat/completions",
                                      headers=headers, json=body)
                r.raise_for_status()
                data = r.json()
        except Exception as e:
            log.warning("简历 AI 非流式调用失败: %s", e)
            raise HTTPException(502, "模型调用失败，请检查主应用设置里的模型配置")
        return data

    async def stream_gen():
        try:
            timeout = httpx.Timeout(connect=15, read=None, write=30, pool=30)
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream("POST", f"{cfg['base_url']}/chat/completions",
                                         headers=headers, json=body) as r:
                    if r.status_code != 200:
                        detail = (await r.aread())[:300].decode("utf-8", "replace")
                        log.warning("简历 AI 上游返回 %s: %s", r.status_code, detail)
                        yield _sse_text_chunk(f"模型请求失败（{r.status_code}），请检查主应用设置里的模型配置。")
                        yield _sse_done()
                        return
                    async for chunk in r.aiter_bytes():
                        if chunk:
                            yield chunk
        except Exception as e:
            log.warning("简历 AI 流式转发中断: %s", e)
            yield _sse_text_chunk("\n\n（连接中断，请重试）")
            yield _sse_done()

    return StreamingResponse(stream_gen(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
# 记忆库 → 简历初稿
# ---------------------------------------------------------------------------
_FACT_KEY_MAP = {
    "姓名": "name", "名字": "name",
    "性别": "gender",
    "电话": "phone", "手机": "phone", "手机号": "phone", "联系电话": "phone",
    "邮箱": "email", "email": "email",
    "学校": "university", "大学": "university", "本科院校": "university",
    "专业": "major",
    "政治面貌": "politicalStatus",
    "个人主页": "website", "主页": "website", "博客": "website", "github": "website",
    "求职意向": "applicationPosition", "应聘岗位": "applicationPosition",
    "目标岗位": "applicationPosition", "期望岗位": "applicationPosition",
    "年龄": "age",
    "出生年月": "birthDate", "出生日期": "birthDate", "生日": "birthDate",
    "籍贯": "hometown", "家乡": "hometown", "微信": "wechat", "微信号": "wechat",
}
_RANGE_RE = re.compile(
    r"((?:19|20)\d{2})\s*[./年\-]?\s*(?:\d{1,2}\s*[月./]?)?\s*[-–—~至到]\s*"
    r"((?:19|20)\d{2}|至今|现在|目前|今)")


def _norm_key(s: str) -> str:
    return (s or "").strip().lower().replace("：", ":")


def _split_fact(text: str) -> tuple[str, str] | None:
    """把 "key: value" 形态的 fact 条目拆开；不是该形态返回 None。"""
    t = (text or "").strip()
    if ":" not in t:
        return None
    key, _, val = t.partition(":")
    key, val = key.strip(), val.strip()
    if not key or not val or len(key) > 12:
        return None
    return key, val


def _title_of(item) -> str:
    md = item.metadata or {}
    title = (md.get("title") or "").strip()
    return title or (item.text or "").strip().split("\n")[0][:40]


def _dates_of(event_time: str) -> tuple[str, str]:
    m = _RANGE_RE.search(event_time or "")
    if not m:
        return "", ""
    start = m.group(1)
    end = "至今" if not m.group(2).isdigit() else m.group(2)
    return start, end


def _split_skills(text: str) -> list[str]:
    seps = re.split(r"[、,，;；\n/]+", text or "")
    return [s.strip().strip("。.") for s in seps if 0 < len(s.strip()) <= 30]


@router.get("/memory-draft")
async def memory_draft(direction: Literal['ai-app', 'algorithm'] = 'ai-app', structure: bool = True, jd: str = ''):
    from ..memory import semantic_memory

    draft = {
        "personalInfo": {}, "education": [], "workExperience": [],
        "skills": [], "projects": [], "honors": [], "summary": "",
    }
    from ..resume_layout import new_resume_defaults
    draft = new_resume_defaults(draft, direction, jd)
    counts = {"info": 0, "honor": 0, "project": 0, "work": 0, "skill": 0, "other": 0}
    degree_facts: list[tuple[str, str]] = []

    for it in list(getattr(semantic_memory, "_items", [])):
        cat = it.category
        text = (it.text or "").strip()
        md = it.metadata or {}

        if cat == "info":
            counts["info"] += 1
            fact = _split_fact(text)
            if fact:
                key, val = fact
                field = _FACT_KEY_MAP.get(key) or _FACT_KEY_MAP.get(_norm_key(key))
                if field:
                    draft["personalInfo"].setdefault(field, val)
                if key in ("学历", "学位"):
                    degree_facts.append((key, val))
                if key in ("学校", "大学", "本科院校") and not draft["education"]:
                    draft["education"].append({
                        "id": 0, "school": val, "degree": "", "major": "",
                        "startDate": "", "endDate": "",
                    })
        elif cat == "honor":
            counts["honor"] += 1
            draft["honors"].append({
                "id": 0,
                "honorName": _title_of(it) or text[:40],
                "date": (it.event_time or "").strip(),
                "description": (it.summary or text).strip(),
            })
        elif cat == "project":
            counts["project"] += 1
            start, end = _dates_of(it.event_time or "")
            draft["projects"].append({
                "id": 0,
                "projectName": _title_of(it) or text[:40],
                "role": "",
                "startDate": start, "endDate": end,
                "briefIntroduction": (it.summary or "").strip(),
                "description": text,
                "originalDescription": text,
                "sources": [{"id": str(it.id), "title": _title_of(it), "text": text}],
            })
        elif cat == "work":
            counts["work"] += 1
            start, end = _dates_of(it.event_time or "")
            draft["workExperience"].append({
                "id": 0,
                "company": _title_of(it),
                "position": "",
                "startDate": start, "endDate": end,
                "description": text,
            })
        elif cat == "other":
            counts['other'] += 1
            section = next((s for s in draft['customSections'] if s['id'] == 'memory-other'), None)
            if section is None:
                section = {'id': 'memory-other', 'title': '其他经历素材', 'visible': True, 'items': []}
                draft['customSections'].append(section)
            section['items'].append({'title': _title_of(it) or text[:40], 'date': it.event_time or '', 'description': text})
        elif cat == "skill":
            counts["skill"] += 1
            names = _split_skills(text) if len(text) > len(_title_of(it)) else [_title_of(it)]
            if not names:
                names = [text[:30]]
            for n in names:
                draft["skills"].append({"id": 0, "skillName": n})

    # 学历事实并入教育条目（如有）
    for deg in degree_facts:
        if draft["education"]:
            draft["education"][0]["degree"] = draft["education"][0]["degree"] or deg[1]
        else:
            draft["education"].append({
                "id": 0, "school": "", "degree": deg[1], "major": "",
                "startDate": "", "endDate": "",
            })

    if structure:
        from ..resumegen import structure_draft
        draft = await structure_draft(draft, direction, jd)
        # Project facts are structured above; legacy rewrite is retained for work entries only.
        work = await _rewrite_first_person({"projects": [], "workExperience": draft["workExperience"]})
        draft['workExperience'] = work['workExperience']

    draft = new_resume_defaults(draft, direction, jd)
    return {"draft": draft, "counts": counts,
            "note": "初稿仅并入空缺字段并追加板块条目（同标题跳过），不会删除已填内容"}


# ---------------------------------------------------------------------------
# 记忆初稿 → 第一人称改写（"本人做了xxxx"；LLM 失败静默退回原文）
# ---------------------------------------------------------------------------
def _extract_json(text: str) -> object:
    """从模型输出提取 JSON（对象或数组），兼容代码围栏。"""
    value = (text or "").strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            value = "\n".join(lines[1:-1]).strip()
    for pattern in (r"\[.*\]", r"\{.*\}"):
        m = re.search(pattern, value, re.S)
        if m:
            return json.loads(m.group(0))
    raise ValueError("模型输出缺少 JSON")


async def _rewrite_first_person(draft: dict) -> dict:
    items: list[dict] = []
    for kind, key in (("projects", "projectName"), ("workExperience", "company")):
        for it in draft.get(kind) or []:
            text = (it.get("description") or "").strip()
            if text:
                items.append({"idx": len(items), "kind": kind,
                              "title": (it.get(key) or "")[:40], "text": text[:500]})
    cfg = _llm_cfg()
    if not items or not cfg["base_url"] or not cfg["api_key"]:
        return draft
    try:
        raw = await llm_client.chat(
            [{"role": "user",
              "content": RESUME_FIRST_PERSON_PROMPT.replace("{items}", json.dumps(items, ensure_ascii=False))}],
            temperature=0.3, max_tokens=2000,
        )
        arr = _extract_json(raw)
        if not isinstance(arr, list):
            return draft
        by_idx = {}
        for entry in arr:
            if isinstance(entry, dict) and isinstance(entry.get("idx"), int) \
                    and isinstance(entry.get("description"), str) and entry["description"].strip():
                by_idx[entry["idx"]] = entry["description"].strip()[:400]
        flat = {kind: list(draft.get(kind) or []) for kind in ("projects", "workExperience")}
        order = [it for kind in ("projects", "workExperience") for it in flat[kind] if (it.get("description") or "").strip()]
        for pos, item in enumerate(order):
            if pos in by_idx:
                item["description"] = by_idx[pos]
    except Exception as e:
        log.warning("简历初稿第一人称改写失败，退回原文: %s", e)
    return draft


# ---------------------------------------------------------------------------
# 自定义模板库（data/resume_templates/<id>/：template.json + 可选预览图）
# ---------------------------------------------------------------------------
_SECTION_KEYS = ["personalInfo", "education", "projects", "workExperience", "skills", "honors", "summary"]
_DEFAULT_TITLES = {"personalInfo": "基本信息", "education": "教育背景", "projects": "项目经历",
                   "workExperience": "工作经历", "skills": "技能特长", "honors": "荣誉奖项",
                   "summary": "自我评价"}
_PREVIEW_EXTS = (".png", ".jpg", ".jpeg")
_TEMPLATE_SOURCE_ZH = {"package": "模板包导入", "document": "简历生成"}


def _templates_dir():
    return DATA_DIR / "resume_templates"


def _template_dir(tid: str):
    root = _templates_dir().resolve()
    p = (root / tid).resolve()
    if not str(p).startswith(str(root) + "\\") and not str(p).startswith(str(root) + "/"):
        raise HTTPException(400, "模板 ID 无效")
    return p


def _sanitize_config(raw: dict, fallback_name: str) -> dict:
    cfg = {
        "version": 1,
        "layout": "single",
        "primary_color": "#2B4C7E",
        "accent_color": "#C47B25",
        "font_size": 14,
        "section_spacing": 10,
        "section_order": list(_SECTION_KEYS),
        "section_titles": dict(_DEFAULT_TITLES),
        "sidebar_sections": ["skills", "honors"],
        "name": fallback_name,
    }
    if str(raw.get("layout") or "").lower() in ("single", "double"):
        cfg["layout"] = str(raw["layout"]).lower()
    for key in ("primary_color", "accent_color"):
        v = str(raw.get(key) or "").strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            cfg[key] = v.lower()
    try:
        fs = int(raw.get("font_size", 14))
        if 11 <= fs <= 20:
            cfg["font_size"] = fs
    except (TypeError, ValueError):
        pass
    try:
        sp = int(raw.get("section_spacing", 10))
        if 4 <= sp <= 24:
            cfg["section_spacing"] = sp
    except (TypeError, ValueError):
        pass
    if isinstance(raw.get("section_order"), list):
        seen = list(dict.fromkeys(k for k in raw["section_order"] if k in _SECTION_KEYS))
        if seen:
            cfg["section_order"] = seen
    if isinstance(raw.get("section_titles"), dict):
        for k, v in raw["section_titles"].items():
            if k in _SECTION_KEYS and isinstance(v, str) and v.strip():
                cfg["section_titles"][k] = v.strip()[:12]
    if isinstance(raw.get("sidebar_sections"), list) and cfg["layout"] == "double":
        ss = [k for k in raw["sidebar_sections"] if k in _SECTION_KEYS and k in cfg["section_order"]]
        if ss:
            cfg["sidebar_sections"] = ss
    name = raw.get("name")
    if isinstance(name, str) and name.strip():
        cfg["name"] = name.strip()[:16]
    return cfg


def _template_meta(d) -> dict:
    meta = json.loads((d / "template.json").read_text(encoding="utf-8"))
    m = meta.get("meta", {})
    m["has_preview"] = any((d / f"preview{ext}").exists() for ext in _PREVIEW_EXTS)
    m["config"] = meta.get("config", {})
    return m


async def _create_template(config: dict, preview: bytes | None, preview_ext: str, source: str) -> dict:
    tid = f"custom-{uuid4().hex[:8]}"
    d = _templates_dir() / tid
    d.mkdir(parents=True, exist_ok=True)
    meta = {"id": tid, "name": config.get("name", "导入模板"),
            "description": f"{_TEMPLATE_SOURCE_ZH.get(source, '导入')} · {config.get('layout', 'single') == 'double' and '双栏' or '单栏'}版式",
            "author": "本地导入", "link": "", "source": source,
            "created_at": datetime.now().isoformat(timespec="seconds")}
    (d / "template.json").write_text(
        json.dumps({"meta": meta, "config": config}, ensure_ascii=False, indent=2), encoding="utf-8")
    if preview:
        (d / f"preview{preview_ext}").write_bytes(preview)
    return {**meta, "has_preview": bool(preview), "config": config}


def _config_from_package(raw: bytes) -> tuple[dict, bytes | None, str]:
    """解析模板包 ZIP：根目录 config.json + 可选 preview.(png|jpg|jpeg)。"""
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise HTTPException(400, "模板包不是有效的 ZIP 文件")
    names = zf.namelist()
    cfg_name = next((n for n in names if n.split("/")[-1] == "config.json"), None)
    if not cfg_name:
        raise HTTPException(400, "模板包缺少 config.json")
    try:
        raw_cfg = json.loads(zf.read(cfg_name).decode("utf-8"))
    except Exception:
        raise HTTPException(400, "模板包的 config.json 无法解析")
    if not isinstance(raw_cfg, dict):
        raise HTTPException(400, "模板包的 config.json 不是 JSON 对象")
    preview_bytes, preview_ext = None, ""
    p_name = next((n for n in names
                   if n.split("/")[-1].lower().startswith("preview")
                   and n.lower().endswith(_PREVIEW_EXTS)), None)
    if p_name:
        preview_bytes = zf.read(p_name)
        preview_ext = "." + p_name.lower().rsplit(".", 1)[-1]
    cfg = _sanitize_config(raw_cfg, str(raw_cfg.get("name") or "导入模板"))
    return cfg, preview_bytes, preview_ext


async def _config_from_resume_text(text: str, fallback_name: str) -> dict:
    """把简历文本交给 LLM 推测样式配置；失败时用默认配置兜底（保证入库）。"""
    clip = text.strip()[:6000]
    cfg_base = config.get_llm_cfg()
    if not cfg_base.get("base_url") or not cfg_base.get("api_key"):
        log.info("简历模板生成：LLM 未配置，使用默认样式配置")
        return _sanitize_config({"name": fallback_name}, fallback_name)
    try:
        raw = await llm_client.chat(
            [{"role": "user",
              "content": RESUME_TEMPLATE_CONFIG_PROMPT.replace("{text}", clip)}],
            temperature=0.2, max_tokens=800,
        )
        parsed = _extract_json(raw)
        if not isinstance(parsed, dict):
            raise ValueError("模板配置不是 JSON 对象")
        return _sanitize_config(parsed, fallback_name)
    except Exception as e:
        log.warning("简历模板样式推测失败，使用默认配置: %s", e)
        return _sanitize_config({"name": fallback_name}, fallback_name)


def _import_one_file(filename: str, raw: bytes, source_hint: str) -> dict:
    """单个文件 → 模板入库。ZIP 走模板包解析；PDF/Word/txt 走文本推测（同步部分）。"""
    low = (filename or "").lower()
    if low.endswith(".zip"):
        cfg, preview, ext = _config_from_package(raw)
        return {"cfg": cfg, "preview": preview, "ext": ext, "source": "package"}
    if low.endswith((".pdf", ".docx", ".txt")):
        from .importer import _extract_text_bytes
        text = _extract_text_bytes(filename, raw)
        if len(text.strip()) < 30:
            raise HTTPException(400, f"「{filename}」未能提取到有效文本，无法识别版式")
        stem = (filename or "导入模板").rsplit(".", 1)[0][:16]
        return {"cfg": None, "text": text, "fallback": stem or "导入模板", "source": "document"}
    raise HTTPException(400, f"「{filename}」不是支持的类型（模板包 ZIP 或 PDF/Word/txt）")


@router.get("/templates")
async def list_templates():
    d = _templates_dir()
    items = []
    if d.exists():
        for sub in sorted(d.iterdir()):
            if sub.is_dir() and (sub / "template.json").exists():
                try:
                    items.append(_template_meta(sub))
                except Exception as e:
                    log.warning("模板元数据读取失败 %s: %s", sub.name, e)
    return {"templates": items}


@router.get("/templates/{tid}")
async def get_template(tid: str):
    d = _template_dir(tid)
    if not (d / "template.json").exists():
        raise HTTPException(404, "模板不存在")
    return _template_meta(d)


@router.get("/templates/{tid}/preview")
async def template_preview(tid: str):
    d = _template_dir(tid)
    for ext in _PREVIEW_EXTS:
        p = d / f"preview{ext}"
        if p.exists():
            mime = "image/png" if ext == ".png" else "image/jpeg"
            return Response(content=p.read_bytes(), media_type=mime)
    raise HTTPException(404, "该模板没有预览图")


@router.delete("/templates/{tid}")
async def delete_template(tid: str):
    d = _template_dir(tid)
    if not d.exists():
        raise HTTPException(404, "模板不存在")
    shutil.rmtree(d)
    return {"ok": True}


@router.post("/templates/import")
async def import_template(file: UploadFile = File(...)):
    raw = await file.read()
    if len(raw) > _MAX_UPLOAD_BYTES:
        raise HTTPException(413, "文件超过 30MB 上限")
    prepared = _import_one_file(file.filename or "", raw, "page")
    if prepared.get("cfg") is None:
        cfg = await _config_from_resume_text(prepared["text"], prepared["fallback"])
        meta = await _create_template(cfg, None, "", "document")
    else:
        meta = await _create_template(prepared["cfg"], prepared["preview"], prepared["ext"], "package")
    return {"template": meta}


async def generate_templates_from_attachments(attachments) -> tuple[int, list[str]]:
    """对话附带文件 → 生成模板入库。返回 (成功数, 模板名列表)；单文件失败跳过。"""
    names: list[str] = []
    for att in attachments[:3]:
        p = DATA_DIR / att.path
        if not p.is_file():
            continue
        try:
            raw = p.read_bytes()
            if len(raw) > _MAX_UPLOAD_BYTES:
                continue
            prepared = _import_one_file(att.filename, raw, "chat")
            if prepared.get("cfg") is None:
                cfg = await _config_from_resume_text(prepared["text"], prepared["fallback"])
                meta = await _create_template(cfg, None, "", "document")
            else:
                meta = await _create_template(prepared["cfg"], prepared["preview"], prepared["ext"], "package")
            names.append(meta["name"])
        except HTTPException as e:
            log.warning("对话模板生成跳过 %s: %s", att.filename, e.detail)
        except Exception as e:
            log.warning("对话模板生成失败 %s: %s", att.filename, e)
    return len(names), names


# ---------------------------------------------------------------------------
# Word 导出（python-docx）：与所选模板结构对齐（单/双栏、配色、侧栏板块）+
# 同套分页合规规则（页眉从第 2 页起、页脚页码域、条目不跨页 keep 规则、统一页边距）。
# docx 无法像素级复刻画布版式，目标是结构与 PDF 高度一致。
# ---------------------------------------------------------------------------
_DOCX_SECTION_ORDER = ["education", "projects", "workExperience", "skills", "honors", "summary"]


def _hex_rgb(v: str):
    from docx.shared import RGBColor
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(v or ""))
    if not m:
        return RGBColor(0x2B, 0x4C, 0x7E)
    h = m.group(1)
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _hex_fill(v: str, toward_white: float = 0.88) -> str:
    """主色调向白色混合，得到侧栏底色填充值（RRGGBB）。"""
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(v or ""))
    if not m:
        return "EDF1F7"
    h = m.group(1)
    parts = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    return "".join(f"{round(c * (1 - toward_white) + 255 * toward_white):02X}" for c in parts)


def _add_field(paragraph, instr: str):
    """插入 Word 域（PAGE / NUMPAGES），渲染时自动计算页码。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), instr)
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    fld.append(r)
    paragraph._p.append(fld)


def _p_bottom_rule(paragraph, hex_color: str):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    pPr = paragraph._p.get_or_add_pPr()
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "2")
    bottom.set(qn("w:color"), hex_color.lstrip("#").upper())
    border.append(bottom)
    pPr.append(border)


def _shade_cell(cell, fill_hex: str):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), fill_hex)
    tcPr.append(shd)


def _drop_leading_empty(cell):
    """表格单元格自带一个空段，填充后移除（避免内容前多一空行）。"""
    p0 = cell.paragraphs[0]
    if not p0.runs and len(cell.paragraphs) > 1:
        p0._p.getparent().remove(p0._p)


def _docx_build(data: dict, style: dict | None = None):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    style = style or {}
    professional = style.get('professional') or str((data.get('resumeSetting') or {}).get('currentTemplate') or '').removeprefix('pro-')
    professional = professional if professional in ('standard', 'project', 'compact', 'reference') else None
    if professional:
        from ..resume_docx import build_professional
        return build_professional(data, professional)
    from ..resumegen import prepare_output
    data = prepare_output(data)
    pi = data.get("personalInfo") or {}
    rs = data.get("resumeSetting") or {}
    titles = {**_DEFAULT_TITLES, **(style.get("section_titles") or {})}
    layout = str(style.get("layout") or "single")
    primary = str(style.get("primary_color") or rs.get("themeColor1") or "#2B4C7E")
    accent = str(style.get("accent_color") or "#C47B25")
    if professional:
        primary, accent, layout = '#111111', '#333333', 'single'
    side_secs = [k for k in (style.get("sidebar_sections") or ["skills", "honors"])
                 if k in _DOCX_SECTION_ORDER]

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "微软雅黑"
    normal.font.size = Pt(10.5)
    normal.paragraph_format.line_spacing = 1.45 if professional == 'compact' else 1.55
    normal._element.get_or_add_rPr()
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")

    # ---- 分页合规：页边距 / 页眉（第 2 页起）/ 页脚页码 ----
    sec0 = doc.sections[0]
    sec0.page_width, sec0.page_height = Cm(21), Cm(29.7)
    sec0.top_margin = Cm(2.2)
    sec0.bottom_margin = Cm(2.0)
    sec0.left_margin = Cm(2.0)
    sec0.right_margin = Cm(2.0)
    if professional:
        top, side = {'standard': (46, 52), 'project': (38, 48), 'compact': (34, 44)}[professional]
        sec0.top_margin = sec0.bottom_margin = Cm(top / 96 * 2.54)
        sec0.left_margin = sec0.right_margin = Cm(side / 96 * 2.54)
    sec0.different_first_page_header_footer = True
    hp = sec0.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hbits = "  ·  ".join(str(x).strip() for x in
                         (pi.get("name"), pi.get("applicationPosition"), pi.get("phone"))
                         if x and str(x).strip())
    if hbits:
        hr = hp.add_run(hbits)
        hr.font.size = Pt(9)
        hr.font.color.rgb = _hex_rgb("#8A8A8A")
    fp = sec0.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = fp.add_run("第 ")
    r.font.size = Pt(9)
    r.font.color.rgb = _hex_rgb("#8A8A8A")
    _add_field(fp, "PAGE")
    r = fp.add_run(" 页 / 共 ")
    r.font.size = Pt(9)
    r.font.color.rgb = _hex_rgb("#8A8A8A")
    _add_field(fp, "NUMPAGES")
    r = fp.add_run(" 页")
    r.font.size = Pt(9)
    r.font.color.rgb = _hex_rgb("#8A8A8A")
    sec0.first_page_header.paragraphs[0].text = ""
    sec0.first_page_footer.paragraphs[0].text = ""

    # ---- 标题块 ----
    head = doc.add_paragraph()
    head.alignment = WD_ALIGN_PARAGRAPH.LEFT if professional else WD_ALIGN_PARAGRAPH.CENTER
    run = head.add_run((pi.get("name") or "简历").strip()[:20])
    run.bold = True
    run.font.size = Pt(22)
    run.font.color.rgb = _hex_rgb(primary)
    position = (pi.get('applicationPosition') or '').strip()
    if professional and not position:
        position = '算法工程' if (data.get('career') or {}).get('direction') == 'algorithm' else 'AI 应用开发'
    if position:
        sub = doc.add_paragraph()
        sub.alignment = WD_ALIGN_PARAGRAPH.LEFT if professional else WD_ALIGN_PARAGRAPH.CENTER
        r2 = sub.add_run(f"求职意向：{position}")
        r2.font.size = Pt(12)
        r2.bold = True
        r2.font.color.rgb = _hex_rgb(accent)
    school = " · ".join(x for x in (pi.get("university"), pi.get("major")) if x)
    contact_parts = [pi.get("gender"), pi.get("age"), pi.get("phone"), pi.get("email"),
                     school if school else None, pi.get("politicalStatus"), pi.get("website")]
    if professional:
        contact_parts = [pi.get('phone'), pi.get('email'), pi.get('website'), school]
    line = " ｜ ".join(str(x).strip() for x in contact_parts if x and str(x).strip())
    if line:
        cp = doc.add_paragraph()
        cp.alignment = WD_ALIGN_PARAGRAPH.LEFT if professional else WD_ALIGN_PARAGRAPH.CENTER
        cr = cp.add_run(line)
        cr.font.size = Pt(9.5)

    order = [k for k in (data.get("sectionOrder") or _DOCX_SECTION_ORDER) if k in _DOCX_SECTION_ORDER]
    order = order or _DOCX_SECTION_ORDER

    def heading(container, text):
        p = container.add_paragraph()
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.space_before = Pt(9)
        p.paragraph_format.space_after = Pt(4)
        run = p.add_run(text)
        run.bold = True
        run.font.size = Pt(13)
        run.font.color.rgb = _hex_rgb(primary)
        _p_bottom_rule(p, primary)

    def body(container, text, bullet=True):
        for ln in (text or "").split("\n"):
            ln = ln.strip()
            if not ln:
                continue
            p = container.add_paragraph(("• " if bullet else "") + ln)
            p.paragraph_format.keep_together = True
            p.paragraph_format.space_after = Pt(2)

    def title_with_date(container, text, date, right_tab=True):
        p = container.add_paragraph()
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.space_after = Pt(2)
        if right_tab and date:
            p.paragraph_format.tab_stops.add_tab_stop(sec0.page_width - sec0.left_margin - sec0.right_margin, WD_TAB_ALIGNMENT.RIGHT)
        r = p.add_run(text)
        r.bold = True
        if date:
            dr = p.add_run(("\t" if right_tab else "　") + date)
            dr.font.size = Pt(9)
            dr.font.color.rgb = _hex_rgb("#8A8A8A")
        return p

    def dates_of(item):
        if professional:
            from ..resumegen import date_range
            return date_range(item)
        s, e = (item.get("startDate") or ""), (item.get("endDate") or "")
        if not s and not e:
            return ""
        return f"{s or '—'} ~ {e or '至今'}"

    def render_section(container, key, compact=False, right_tab=True):
        if key == "education":
            items = data.get("education") or []
            if not items:
                return
            heading(container, titles["education"])
            for it in items:
                tail = " · ".join(x for x in (it.get("degree"), it.get("major")) if x)
                text = it.get("school", "") + (f"（{tail}）" if tail else "")
                title_with_date(container, text, dates_of(it), right_tab)
        elif key == "projects":
            items = [p for p in (data.get('projects') or []) if p.get('included') is not False and str(p.get('projectName') or '').strip()]
            if not items:
                return
            heading(container, titles["projects"])
            for it in items:
                role = f"（{it['role']}）" if it.get("role") else ""
                title_with_date(container, f"{it.get('projectName', '')}{role}",
                                dates_of(it), right_tab)
                if isinstance(it.get('blocks'), list):
                    from ..resumegen import blocks_of
                    for block in blocks_of(it):
                        if not block['visible'] or not block['text'].strip():
                            continue
                        p = container.add_paragraph()
                        p.paragraph_format.keep_with_next = block['key'] not in ('intro', 'stack')
                        p.paragraph_format.space_after = Pt(1)
                        label = p.add_run(block['label'] + ('：' if block['key'] in ('intro','stack') else ''))
                        label.bold = True
                        label.font.size = Pt(9)
                        label.font.color.rgb = _hex_rgb('#555555')
                        if block['key'] in ('intro', 'stack'):
                            p.add_run(block['text'])
                        else:
                            body(container, block['text'])
                else:
                    if it.get('briefIntroduction'):
                        body(container, it['briefIntroduction'], bullet=False)
                    body(container, it.get('description') or '')
        elif key == "workExperience":
            items = data.get("workExperience") or []
            if not items:
                return
            heading(container, titles["workExperience"])
            for it in items:
                pos = f"（{it['position']}）" if it.get("position") else ""
                title_with_date(container, f"{it.get('company', '')}{pos}", dates_of(it), right_tab)
                body(container, it.get("description") or "")
        elif key == "skills":
            items = data.get("skills") or []
            if not items:
                return
            heading(container, titles["skills"])
            for it in items:
                name = (it.get("skillName") or "").strip()
                if name:
                    p = container.add_paragraph("• " + name)
                    p.paragraph_format.keep_together = True
                    p.paragraph_format.space_after = Pt(2)
        elif key == "honors":
            items = data.get("honors") or []
            if not items:
                return
            heading(container, titles["honors"])
            for it in items:
                text = it.get("honorName", "")
                if it.get("date"):
                    text += f"（{it['date']}）"
                p = container.add_paragraph(text)
                p.paragraph_format.keep_together = True
                p.paragraph_format.space_after = Pt(2)
                if it.get("description"):
                    body(container, it["description"])
        elif key == "summary":
            text = (data.get("summary") or "").strip()
            if text:
                heading(container, titles["summary"])
                body(container, text, bullet=False)

    if layout == "double":
        table = doc.add_table(rows=1, cols=2)
        table.autofit = False
        left, right = table.rows[0].cells
        left.width = Cm(5.8)
        right.width = Cm(11.2)
        _shade_cell(left, _hex_fill(primary))
        # 侧栏：联系方式 + 侧栏板块
        heading(left, "联系方式")
        for v in (pi.get("gender"), pi.get("age"), pi.get("phone"), pi.get("email"),
                  pi.get("politicalStatus"), pi.get("website")):
            v = str(v or "").strip()
            if v:
                p = left.add_paragraph(v)
                p.paragraph_format.keep_together = True
                p.paragraph_format.space_after = Pt(2)
        for k in side_secs:
            render_section(left, k, compact=True, right_tab=False)
        _drop_leading_empty(left)
        _drop_leading_empty(right)
        # 主栏：其余板块
        for k in [x for x in order if x not in side_secs]:
            render_section(right, k)
    else:
        for k in order:
            render_section(doc, k)
    return doc


class DocxExportRequest(BaseModel):
    data: dict
    style: dict | None = None


class ProjectStructureRequest(BaseModel):
    project: dict
    direction: Literal['ai-app', 'algorithm'] = 'ai-app'
    jd: str = Field(default='', max_length=6000)
    block_key: Literal['intro', 'work', 'challenge', 'results', 'stack'] | None = None


class DraftStructureRequest(BaseModel):
    draft: dict
    direction: Literal['ai-app', 'algorithm'] = 'ai-app'
    jd: str = Field(default='', max_length=6000)


class ProjectRecommendRequest(BaseModel):
    projects: list[dict] = Field(default_factory=list, max_length=80)
    direction: Literal['ai-app', 'algorithm'] = 'ai-app'
    jd: str = Field(default='', max_length=6000)


class PdfExportRequest(BaseModel):
    data: dict
    variant: Literal['standard', 'project', 'compact', 'reference'] | None = None


@router.get('/capabilities')
async def resume_capabilities():
    return {'role_selection': True, 'role_research': True, 'professional_variants': ['reference', 'standard', 'project', 'compact'],
            'default_template': 'pro-reference', 'default_page_mode': 'single', 'custom_sections': True}


def _validate_resume_payload(data):
    if len(json.dumps(data, ensure_ascii=False).encode('utf-8')) > _MAX_RESUME_BYTES:
        raise HTTPException(413, '简历内容过大')
    for key in ('projects', 'education', 'workExperience', 'skills', 'honors', 'customSections'):
        items = data.get(key, [])
        if not isinstance(items, list) or len(items) > 80 or any(not isinstance(it, dict) for it in items):
            raise HTTPException(400, f'{key}内容格式无效或条目过多')
    for section in data.get('customSections') or []:
        if not isinstance(section.get('items', []), list) or len(section.get('items', [])) > 80 or any(not isinstance(i, dict) for i in section.get('items', [])):
            raise HTTPException(400, '自定义板块内容格式无效或条目过多')
    if not isinstance(data.get('sectionConfig', {}), dict) or any(not isinstance(v, dict) for v in data.get('sectionConfig', {}).values()):
        raise HTTPException(400, '板块配置格式无效')


@router.post('/project/structure')
async def project_structure(req: ProjectStructureRequest):
    from ..resumegen import structure_project
    _validate_resume_payload({'projects': [req.project]})
    return await structure_project(req.project, req.direction, req.jd, req.block_key)


@router.post('/draft/structure')
async def draft_structure(req: DraftStructureRequest):
    from ..resumegen import structure_draft
    _validate_resume_payload(req.draft)
    return {'draft': await structure_draft(req.draft, req.direction, req.jd)}


from ..resume_roles import PlanInput, SelectionInput


@router.post('/role-plan')
async def role_plan(req: PlanInput):
    if req.draft is not None:
        _validate_resume_payload(req.draft)
        if not isinstance(req.draft.get('personalInfo', {}), dict):
            raise HTTPException(422, '个人信息格式无效')
    from ..resume_roles import create_plan
    try:
        return await create_plan(req)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get('/role-plan/{identity}')
async def get_role_plan(identity: str):
    from ..resume_roles import load_plan, public_plan
    try:
        return public_plan(load_plan(identity))
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None


@router.post('/role-plan/{identity}/generate')
async def generate_role_plan(identity: str, req: SelectionInput):
    from ..resume_roles import save_plan
    try:
        return await save_plan(identity, req)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post('/project/recommend')
async def project_recommend(req: ProjectRecommendRequest):
    from ..resumegen import recommend_projects
    _validate_resume_payload({'projects': req.projects})
    return {'projects': recommend_projects(req.projects, req.direction, req.jd), 'note': '基于材料关键词与内容完整度的建议，可手动调整'}


@router.post('/export/pdf')
async def export_resume_pdf(req: PdfExportRequest):
    from ..resumegen import export_pdf
    _validate_resume_payload(req.data)
    try:
        payload = await asyncio.to_thread(export_pdf, req.data, req.variant)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        raise HTTPException(503, str(e) if isinstance(e, RuntimeError) else 'PDF导出超时，请重试')
    name = str((req.data.get('personalInfo') or {}).get('name') or 'export')[:20]
    return Response(payload, media_type='application/pdf', headers={'content-disposition': f"attachment; filename*=UTF-8''{quote(f'简历-{name}.pdf')}"})


@router.post("/export/docx")
async def export_docx(req: DocxExportRequest):
    _validate_resume_payload(req.data)
    pagination = 'multi'
    try:
        doc = await asyncio.to_thread(_docx_build, req.data, req.style)
        if (req.data.get('career') or {}).get('pageMode') == 'single':
            from ..resume_docx import check_single_page
            variant = (req.style or {}).get('professional') or str((req.data.get('resumeSetting') or {}).get('currentTemplate') or '').removeprefix('pro-')
            if variant not in ('standard', 'project', 'compact', 'reference'):
                raise ValueError('单页模式请选择参考布局版或其他专业版式')
            pagination = await asyncio.to_thread(check_single_page, doc, req.data, variant)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except (RuntimeError, subprocess.TimeoutExpired):
        raise HTTPException(503, 'Word 分页检查暂时无法完成，请重试或使用多页模式')
    except Exception as e:
        log.warning("Word 导出失败: %s", e)
        raise HTTPException(500, "Word 生成失败，请检查简历数据后重试")
    buf = io.BytesIO()
    doc.save(buf)
    name = ((req.data.get("personalInfo") or {}).get("name") or "").strip()[:20]
    filename = quote(f"简历-{name}.docx") if name else quote("简历.docx")
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}", 'X-Resume-Pagination': pagination},
    )

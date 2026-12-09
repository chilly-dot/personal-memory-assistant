"""学术PPT生成流水线：素材提取 → 摘要 → 内容填充 → Node 渲染 → 预览渲染 → 确定性 QA。

大纲在 API 层生成（用户可编辑），本模块从确认后的大纲出发产出最终交付物：
deck.pptx / previews/ / montage.png / qa-report.json / qa-note.md。
LLM 调用全部 try + 降级（铁律），prompt 只在 backend/llm/prompts.py。
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import hashlib
import logging
import os
import re
import subprocess
from ..external_programs import run_program
import sys
from pathlib import Path
from typing import Any, Optional

from ..config import DATA_DIR, config
from ..llm.client import llm_client
from ..llm.prompts import PPT_CONTENT_PROMPT, PPT_CONTENT_REPAIR_NOTE, PPT_DIGEST_PROMPT
from .spec import (
    DeckSlide,
    DeckSpec,
    Outline,
    FIGURE_LAYOUTS,
    SCENARIOS,
    extract_json,
    scan_forbidden_text,
    validate_deck_spec,
)

log = logging.getLogger(__name__)

PRESENTATIONS_DIR = "presentations"
ASSETS_DIRNAME = "assets"
SOURCE_DIRNAME = "source"
PREVIEW_DIRNAME = "previews"
DRAFTS_DIRNAME = "_drafts"
UPLOADS_DIRNAME = "_uploads"

_DIGEST_MAX_CHARS = 30000
_MEMORIES_MAX_CHARS = 4000
_CONTENT_BATCH = 5

# 进度注册表（进程内；服务重启后由 meta.json 的 status 标记为 interrupted）
from ..runtime_paths import ScopedDict
JOBS = ScopedDict()

STAGE_LABELS = {
    "extract": "提取素材文本",
    "digest": "提炼素材要点",
    "content": "撰写页面内容",
    "art": "整理图形与配图",
    "write": "生成 PPTX",
    "render": "渲染预览",
    "qa": "确定性质检",
    "done": "完成",
    "failed": "失败",
}


def _ppt_root() -> Path:
    return DATA_DIR / PRESENTATIONS_DIR


def presentation_dir(pid: str) -> Path:
    return _ppt_root() / pid


def _atomic_write_json(path: Path, data: Any) -> None:
    from ..persistence.core_store import atomic_json
    atomic_json(path, data)


def set_stage(pid: str, stage: str, pct: int, message: str = "") -> None:
    if JOBS.get(pid,{}).get('stage') != stage:
        from ..diagnostics import record
        record('ppt.stage',task_id=pid,stage=stage,status='error' if stage=='failed' else 'ok')
    JOBS[pid] = {"stage": stage, "pct": pct, "message": message or STAGE_LABELS.get(stage, stage),
                 "error": JOBS.get(pid, {}).get("error"), "done": stage in ("done", "failed"),
                 "updated_at": _dt.datetime.now().isoformat(timespec="seconds")}
    meta = _read_meta(pid)
    if meta:
        meta.update(stage=stage, pct=pct)
        _atomic_write_json(presentation_dir(pid) / 'meta.json', meta)
    log.info("ppt %s [%s] %s", pid, stage, JOBS[pid]["message"])


def _fail(pid: str, err: str) -> None:
    from ..diagnostics import record
    record('ppt.stage',task_id=pid,stage='failed',status='error',error='INTERNAL_ERROR')
    JOBS[pid] = {**JOBS.get(pid, {}), "failed_stage": JOBS.get(pid, {}).get('stage'), "stage": "failed", "message": "生成未通过核对", "error": err, "done": True,
                 "updated_at": _dt.datetime.now().isoformat(timespec="seconds")}
    log.warning("ppt %s 失败: %s", pid, err)


# ---------------------------------------------------------------------------
# 工具链探测（soffice / pdftoppm）
# ---------------------------------------------------------------------------

def _tool_candidates() -> dict[str, list[Path]]:
    # 环境变量显式指定 > 源码树 tools/ 目录（按代码文件位置推导）> 常见安装位置 > PATH
    code_root = Path(__file__).resolve().parents[2]  # backend/pptgen/pipeline.py → 项目根
    from ..runtime_paths import ROOT_DATA_DIR
    data_root = ROOT_DATA_DIR.parent.parent
    soffice_env = os.environ.get("PM_SOFFICE_PATH")
    poppler_env = os.environ.get("PM_PDFTOPPM_PATH")
    roots = []
    for root in (code_root, data_root):
        for name in (root / "tools", root / "personal-memory" / "tools"):
            if name.is_dir() and name not in roots:
                roots.append(name)
    soffice: list[Path] = [Path(soffice_env)] if soffice_env else []
    poppler: list[Path] = [Path(poppler_env)] if poppler_env else []
    for r in roots:
        soffice.append(r / "LibreOffice" / "program" / "soffice.com")
        soffice.append(r / "LibreOffice" / "program" / "soffice.exe")
        poppler.append(r / "poppler-24.08.0" / "Library" / "bin" / "pdftoppm.exe")
        poppler.append(r / "poppler" / "Library" / "bin" / "pdftoppm.exe")
    soffice += [Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
                Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe")]
    return {"soffice": soffice, "pdftoppm": poppler}


def detect_tools() -> dict[str, Optional[str]]:
    """返回 soffice/pdftoppm 的可执行路径（找不到为 None）。"""
    import shutil as _shutil

    found: dict[str, Optional[str]] = {"soffice": None, "pdftoppm": None}
    for name, candidates in _tool_candidates().items():
        for cand in candidates:
            try:
                if cand.is_file():
                    found[name] = str(cand)
                    break
            except OSError:
                continue
        if not found[name]:
            which = _shutil.which(name)
            if which:
                found[name] = which
    return found


def _render_env(tools: dict[str, Optional[str]]) -> dict[str, str]:
    """给 render_preview.py 注入 PATH，使其 shutil.which 能找到 soffice/pdftoppm。"""
    env = dict(os.environ)
    extra: list[str] = []
    for key in ("soffice", "pdftoppm"):
        p = tools.get(key)
        if p:
            extra.append(str(Path(p).parent))
    if extra:
        env["PATH"] = os.pathsep.join(extra) + os.pathsep + env.get("PATH", "")
    return env


# ---------------------------------------------------------------------------
# 素材
# ---------------------------------------------------------------------------

async def _memory_snippets(memory_ids: list[str]) -> list[dict[str, str]]:
    """按 id 取记忆文本（复用记忆层，不走 HTTP）。"""
    if not memory_ids:
        return []
    try:
        from ..memory import semantic_memory
        items = await semantic_memory.list_all()
    except Exception as e:  # 铁律：静默降级
        log.warning("读取记忆库失败，跳过记忆素材: %s", e)
        return []
    wanted = set(memory_ids)
    out: list[dict[str, str]] = []
    for it in items:
        if getattr(it, "id", "") in wanted:
            out.append({"title": (getattr(it, "metadata", {}) or {}).get("title", "") or it.summary,
                        "text": it.text or it.summary or ""})
    return out


def _format_memories(snippets: list[dict[str, str]]) -> str:
    if not snippets:
        return "（无）"
    parts = [f"- 【{s['title'][:30]}】{s['text'][:300]}" for s in snippets]
    text = "\n".join(parts)
    return text[:_MEMORIES_MAX_CHARS]


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[: int(limit * 0.7)]
    tail = text[-int(limit * 0.3):]
    return head + "\n……（中间内容过长已省略）……\n" + tail


# ---------------------------------------------------------------------------
# LLM 步骤（try + 降级）
# ---------------------------------------------------------------------------

async def _llm_json(prompt: str, *, max_tokens: int, temperature: float = 0.3) -> Any:
    cfg = config.get_llm_cfg()
    if not (cfg.get("base_url") and cfg.get("api_key")):
        raise RuntimeError("LLM 未配置")
    raw = await llm_client.chat([{"role": "user", "content": prompt}],
                                temperature=temperature, max_tokens=max_tokens)
    return extract_json(raw)


async def _digest_source(text: str) -> dict[str, Any]:
    prompt = PPT_DIGEST_PROMPT.replace("{text}", _truncate(text, _DIGEST_MAX_CHARS))
    try:
        data = await _llm_json(prompt, max_tokens=3500)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        log.warning("素材摘要失败，退回原文截断: %s", e)
        return {"topic": "", "background": [], "methods": [], "results": [],
                "discussion": [], "conclusions": [], "key_terms": [], "figures": [],
                "_raw_fallback": _truncate(text, 6000)}


def _digest_text(digest: dict[str, Any]) -> str:
    """把摘要 dict 拼成 prompt 用纯文本。"""
    if digest.get("_raw_fallback"):
        return str(digest["_raw_fallback"])
    lines: list[str] = []
    if digest.get("topic"):
        lines.append(f"主题：{digest['topic']}")
    for key, label in (("background", "背景"), ("methods", "方法"), ("results", "结果"),
                       ("discussion", "讨论"), ("conclusions", "结论")):
        vals = [str(v) for v in (digest.get(key) or []) if str(v).strip()]
        if vals:
            lines.append(f"{label}：" + "；".join(vals))
    terms = [str(v) for v in (digest.get("key_terms") or []) if str(v).strip()]
    if terms:
        lines.append("关键术语：" + "、".join(terms[:12]))
    figs = [str(v) for v in (digest.get("figures") or []) if str(v).strip()]
    if figs:
        lines.append("重要图表：" + "；".join(figs[:8]))
    return "\n".join(lines) or "（摘要为空）"


def _fallback_slide(page: Any) -> DeckSlide:
    """内容填充失败时的确定性兜底页（输入为大纲页或已有 DeckSlide）。
    注意：不产出"待补充"字样（禁用词），缺内容就退为已有要点。"""
    if isinstance(page, DeckSlide):
        layout = page.layout
        if layout == "conclusion" and not page.conclusions:
            layout = "bullets"
        elif layout == "quote" and not page.quote_text:
            layout = "bullets"
        elif layout == "table" and not (page.table and page.table.get("rows")):
            layout = "bullets"
        elif layout == "chart" and not page.chart:
            layout = "bullets"
        elif layout in FIGURE_LAYOUTS and not page.figure:
            layout = "bullets"
        elif layout in ("twoCol", "cards3", "flow") and not (page.cols or page.cards or page.steps):
            layout = "bullets"
        return page.model_copy(update={"layout": layout})
    bullets = [page.core] if getattr(page, "core", "") else []
    return DeckSlide(layout="bullets", title=page.title, kicker=getattr(page, "section", ""),
                     bullets=bullets)


_FRAMEWORK_LAYOUTS = {"cover", "agenda", "section", "closing"}


class ContentCheckError(RuntimeError):
    def __init__(self, message: str, report: dict):
        super().__init__(message)
        self.report = report


def _content_response(raw, batch, pending, start):
    """Align explicit IDs/titles; a partial response must never shift pages."""
    if isinstance(raw, dict):
        raw = raw.get('slides', [raw])
    if not isinstance(raw, list):
        raise ValueError('模型必须返回页面JSON数组')
    result = {}
    titles = [s.title for s in batch]
    positional = pending if len(raw) == len(pending) else list(range(len(batch))) if len(raw) == len(batch) else []
    for position, item in enumerate(raw):
        if not isinstance(item, dict): continue
        if 'idx' in item:
            idx = item['idx']
            if not isinstance(idx, int) or isinstance(idx, bool):
                raise ValueError('页面idx必须为输入中的整数编号')
            i = idx - start
            if not 0 <= i < len(batch):
                raise ValueError('模型返回了不属于本批的页面idx')
        elif item.get('title') in titles and titles.count(item['title']) == 1:
            i = titles.index(item['title'])
        elif positional:
            i = positional[position]
        else:
            raise ValueError('部分页面缺少可匹配的idx或标题，请按输入编号返回')
        if i in result: raise ValueError('模型返回重复的页面编号')
        result[i] = item
    return result


def _content_request_issue(error):
    import httpx
    if isinstance(error, (httpx.TimeoutException, TimeoutError)):
        return {'category': 'request', 'reason': '文字模型请求超时，请检查服务后重试'}
    if isinstance(error, httpx.HTTPStatusError):
        return {'category': 'request', 'reason': f'文字模型请求失败（HTTP {error.response.status_code}），请检查配置、权限或服务状态'}
    if isinstance(error, httpx.RequestError):
        return {'category': 'request', 'reason': '文字模型网络连接失败，请检查服务后重试'}
    if isinstance(error, ValueError):
        return {'category': 'format', 'reason': str(error)[:180] if str(error).startswith(('模型', '页面', '部分')) else '模型回复缺少可解析的页面JSON，请重试'}
    return {'category': 'request', 'reason': '文字模型调用失败，请检查模型配置和服务状态后重试'}


async def _fill_content(spec: DeckSpec, digest_text: str, memories: str,
                        original: str = "", pid: str | None = None) -> list[str]:
    """Fill pages, repair only failures, and persist distinct per-page checks."""
    from .evidence import evidence_catalog, resolve_evidence, fit_explanations, check_slide, issue_details
    from pydantic import ValidationError
    warns = []
    source = original or digest_text
    catalog = evidence_catalog(source)
    excerpts = "\n\n".join(f"[{k}]\n{v}" for k, v in catalog.items())
    cache_path = presentation_dir(pid) / 'content-checkpoint.json' if pid else None
    cache_key = hashlib.sha256((source + spec.model_dump_json()).encode()).hexdigest()
    page_cache = {}
    if cache_path and cache_path.exists():
        saved = json.loads(cache_path.read_text(encoding='utf-8'))
        if saved.get('key') == cache_key:
            page_cache = saved.get('pages', {})
    content_idx = [i for i, s in enumerate(spec.slides) if s.layout not in _FRAMEWORK_LAYOUTS]
    report = {'total': len(content_idx), 'source_chars': len(source), 'pages': [
        {'page': idx + 1, 'title': spec.slides[idx].title, 'layout': spec.slides[idx].layout,
         'status': 'pending', 'attempts': 0, 'issues': [], 'history': []} for idx in content_idx]}

    def persist():
        report['passed'] = sum(p['status'] in ('passed', 'repaired') for p in report['pages'])
        report['failed'] = sum(p['status'] in ('failed', 'omitted') for p in report['pages'])
        if pid:
            pdir = presentation_dir(pid)
            _atomic_write_json(pdir / 'content-report.json', report)
            meta = _read_meta(pid); meta['content_report'] = report
            _atomic_write_json(pdir / 'meta.json', meta)

    for start in range(0, len(content_idx), _CONTENT_BATCH):
        batch_idx = content_idx[start:start + _CONTENT_BATCH]
        batch = [spec.slides[i] for i in batch_idx]
        pending = list(range(len(batch))); verified = {}; previous = {}
        for i in list(pending):
            raw = page_cache.get(str(batch_idx[i]))
            if raw:
                candidate = DeckSlide.model_validate(raw)
                if not check_slide(candidate, source):
                    verified[i] = candidate; pending.remove(i)
                    report['pages'][start+i].update(status='passed', restored=True)
        for attempt in (1, 2, 3):
            if not pending: break
            pages = [{'idx': start + i, 'title': batch[i].title, 'layout': batch[i].layout,
                      'section': batch[i].kicker, 'core': batch[i].bullets[0] if batch[i].bullets else '',
                      'figure': batch[i].figure, 'need': batch[i].need} for i in pending]
            prompt = PPT_CONTENT_PROMPT.format(
                forbidden='、'.join(['模板DNA', '生产规划表', '视觉底稿', 'archetype', '本页重点',
                                    '一句话结论', '支持证据', '作者解释', '作为AI', '以下是为你生成', 'TODO', '示例文本']),
                slides_json=json.dumps(pages, ensure_ascii=False, indent=1),
                digest=digest_text, memories=memories, original=excerpts)
            if attempt > 1:
                prompt += PPT_CONTENT_REPAIR_NOTE.format(
                    previous=json.dumps([previous.get(i) for i in pending], ensure_ascii=False),
                    problems=json.dumps([report['pages'][start+i] for i in pending], ensure_ascii=False))
            for i in pending: report['pages'][start+i]['attempts'] = attempt
            try:
                raw = await _llm_json(prompt, max_tokens=6000, temperature=0.3)
                aligned = _content_response(raw, batch, pending, start)
            except Exception as error:
                issue = _content_request_issue(error)
                for i in pending:
                    record = report['pages'][start+i]
                    record['issues'] = [issue]; record['history'].append({'attempt': attempt, 'issues': [issue]})
                persist()
                continue
            for i in list(pending):
                record = report['pages'][start+i]; os_slide = batch[i]
                item = aligned.get(i); previous[i] = item
                repaired = False
                try:
                    if not item: raise ValueError('模型未返回本页内容，请按idx补齐')
                    resolved = resolve_evidence(item, catalog)
                    candidate = DeckSlide(**{**resolved, 'layout': os_slide.layout,
                                             'title': resolved.get('title') or os_slide.title,
                                             'kicker': resolved.get('kicker') or os_slide.kicker,
                                             'figure': os_slide.figure, 'art_prompt': os_slide.art_prompt})
                    # Check ALL original visible claims before moving excess text to
                    # notes; hiding an invented number must not bypass validation.
                    issues = issue_details(check_slide(candidate, source))
                    blocking = [v for v in issues if v['category'] != 'layout']
                    if not blocking:
                        fitted = fit_explanations(candidate.model_dump(), os_slide.layout)
                        repaired = fitted != candidate.model_dump()
                        candidate = DeckSlide(**fitted)
                        issues = issue_details(check_slide(candidate, source))
                    else:
                        issues = blocking
                except ValidationError:
                    issues = [{'category': 'format', 'reason': '页面字段类型错误，请按所选版式的JSON字段返回'}]
                except ValueError as error:
                    reason = str(error)
                    category = 'evidence' if reason.startswith('evidence_ids') else 'format'
                    issues = [{'category': category, 'reason': reason[:180]}]
                except Exception:
                    issues = [{'category': 'format', 'reason': '页面内容结构无法解析，请按版式字段重新生成'}]
                record['issues'] = issues
                record['history'].append({'attempt': attempt, 'issues': issues})
                if not issues:
                    verified[i] = candidate; pending.remove(i)
                    record['status'] = 'repaired' if repaired or attempt > 1 else 'passed'
                    page_cache[str(batch_idx[i])] = candidate.model_dump(mode='json')
            if cache_path:
                _atomic_write_json(cache_path, {'key': cache_key, 'pages': page_cache})
            persist()
        for i, os_slide in enumerate(batch):
            record = report['pages'][start+i]
            if i in verified:
                spec.slides[batch_idx[i]] = verified[i]
            else:
                record['status'] = 'failed' if os_slide.layout == 'illustration' else 'omitted'
                spec.slides[batch_idx[i]] = None
                reasons = '；'.join(v['reason'] for v in record['issues'])
                warns.append(f'页面「{os_slide.title}」未通过核对，已省略：{reasons}')
        persist()
        if pid:
            completed = min(start + len(batch), len(content_idx))
            set_stage(pid, 'content', 40 + int(24 * completed / max(1,len(content_idx))),
                      f'正文核对 {completed}/{len(content_idx)} 页，已通过 {report["passed"]} 页')
    persist()
    failed = [p for p in report['pages'] if p['status'] in ('failed', 'omitted')]
    concepts = [p for p in failed if p['layout'] == 'illustration']
    if concepts:
        p = concepts[0]
        reason = '；'.join(v['reason'] for v in p['issues'])
        raise ContentCheckError(f'概念配图页「{p["title"]}」未通过正文核对：{reason}；请查看逐页核对详情。', report)
    spec.slides = [s for s in spec.slides if s is not None]
    remaining = report['passed']
    if not remaining or remaining < len(content_idx) * .6:
        categories = {v['category'] for p in failed for v in p['issues']}
        label = '文字模型调用失败' if categories == {'request'} else '模型正文格式核对未通过' if categories == {'format'} else '正文核对未通过'
        details = '；'.join(f'「{p["title"]}」：'+ '、'.join(v['reason'] for v in p['issues']) for p in failed[:2])
        raise ContentCheckError(f'{label}：计划{len(content_idx)}页，通过{remaining}页，{len(failed)}页未通过。{details}。已停止导出，请查看逐页核对详情。', report)
    return warns


# ---------------------------------------------------------------------------
# 渲染与 QA
# ---------------------------------------------------------------------------

def _run_node_renderer(spec: DeckSpec, pdir: Path) -> Path:
    assets_dir = Path(__file__).parent / "assets"
    spec_path = pdir / "deck.json"
    _atomic_write_json(spec_path, json.loads(spec.model_dump_json()))
    out_path = pdir / "deck.pptx"
    fig_dir = pdir / ASSETS_DIRNAME
    bundled_node = Path(__file__).resolve().parents[2] / "tools" / "node" / "node.exe"
    node_cmd = str(bundled_node) if bundled_node.is_file() else "node"
    cmd = [node_cmd, str(assets_dir / "deck_renderer.js"), str(spec_path), str(out_path), str(fig_dir)]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = run_program(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                          cwd=str(assets_dir), creationflags=creationflags)
    if proc.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f"PPTX 渲染失败: {(proc.stderr or proc.stdout or '').strip()[:400]}")
    from .package import repair_phantom_masters
    repair_phantom_masters(out_path)
    return out_path


def _render_previews(pdir: Path, tools: dict[str, Optional[str]]) -> Optional[Path]:
    """渲染每页 PNG + montage；工具缺失时返回 None（状态里说明）。"""
    if not (tools.get("soffice") and tools.get("pdftoppm")):
        return None
    from ..pptqa.render_preview import render
    try:
        render(pdir / 'deck.pptx', pdir / PREVIEW_DIRNAME, dpi=96,
               montage=pdir / 'montage.png', soffice=tools['soffice'], pdftoppm=tools['pdftoppm'])
    except Exception as error:
        log.warning('预览渲染失败: %s', error)
        raise RuntimeError('预览转换失败，PPTX已保留，可在历史作品中继续生成') from error
    return pdir / 'montage.png'


def _run_qa(pdir: Path, profile: str) -> tuple[dict[str, Any], list[str]]:
    """确定性静态 QA + 哈希校验 + QA 笔记。返回 (report, warns)。"""
    from ..pptqa import qa_pptx
    from ..pptqa.common import write_json

    deck = pdir / "deck.pptx"
    report = qa_pptx.inspect_pptx(deck, None, profile=profile)
    report_path = pdir / "qa-report.json"
    write_json(report_path, report)

    warns: list[str] = []
    # 哈希校验（verify_final_qa 的进程内等价：报告必须对得上当前文件字节）
    try:
        import hashlib
        details = report.get("details") or {}
        sha = hashlib.sha256(deck.read_bytes()).hexdigest()
        if details.get("sha256") != sha:
            warns.append("QA 报告哈希与当前 PPTX 不一致")
        errors = [i for i in (report.get("issues") or []) if i.get("severity") == "error"]
        if errors:
            warns.append(f"存在 {len(errors)} 个阻断级 QA 错误，请查看质检报告")
    except Exception as e:
        warns.append(f"QA 哈希校验异常: {e}")

    # QA 笔记（失败不阻断）
    try:
        from ..pptqa.export_qa_note import render_qa_note
        (pdir / 'qa-note.md').write_text(render_qa_note(report), encoding='utf-8')
    except Exception as e:
        log.warning("导出 QA 笔记失败: %s", e)
    return report, warns


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

async def _generate_concept_images(pid: str, pdir: Path, spec: DeckSpec, limit: int, mode: str | None = None) -> None:
    """Validate the complete deck before making any charged generation request."""
    from .illustrations import generate_illustration
    planned=[(i,s) for i,s in enumerate(spec.slides,1) if s.layout=='illustration']
    budget=min(10,max(0,limit))
    if len(planned)>budget:
        raise RuntimeError(f'整份PPT概念生图超过张数限制（最多{budget}张），请修改大纲。')
    if mode == 'auto' and not planned:
        raise RuntimeError('Auto至少生成1张概念图，当前没有配图页。')
    if mode == 'manual' and len(planned) != budget:
        raise RuntimeError(f'固定数量要求{budget}张概念图，当前{len(planned)}页，请修改大纲。')
    if any(not s.art_prompt.strip() for _,s in planned):
        raise RuntimeError('概念配图页缺少提示词，请修改大纲。')
    cache_path = pdir / 'illustration-checkpoint.json'
    completed = json.loads(cache_path.read_text(encoding='utf-8')) if cache_path.exists() else {}
    for count,(i,s) in enumerate(planned,1):
        label = f'Auto按需，共{len(planned)}张，上限{budget}张' if mode == 'auto' else f'本次固定{budget}张'
        set_stage(pid,'art',65 + int(10*(count-1)/max(1,len(planned))),f'生成概念示意图 {count}/{len(planned)}（{label}）')
        try:
            key = hashlib.sha256((str(i) + s.title + s.art_prompt).encode()).hexdigest()
            previous = completed.get(key, {})
            cached = pdir / ASSETS_DIRNAME / previous.get('file', '__missing__')
            if cached.resolve().is_relative_to((pdir / ASSETS_DIRNAME).resolve()) and cached.is_file() and hashlib.sha256(cached.read_bytes()).hexdigest() == previous.get('sha256'):
                s.figure = previous['file']
            else:
                s.figure=await generate_illustration(pdir,i,s.art_prompt,s.title)
            if not s.figure or not (pdir / ASSETS_DIRNAME / s.figure).is_file():
                raise RuntimeError('生图接口未返回可用的本地图片')
            completed[key] = {'file': s.figure, 'sha256': hashlib.sha256((pdir / ASSETS_DIRNAME / s.figure).read_bytes()).hexdigest()}
            _atomic_write_json(cache_path, completed)
        except Exception as e:
            raise RuntimeError(f'概念图「{s.title}」生成失败（已生成{count-1}/{len(planned)}张）：{e}') from e
        meta = _read_meta(pid)
        if pdir.is_dir():
            meta['generated_illustrations'] = count
            _atomic_write_json(pdir / 'meta.json', meta)
        s.source=''
        s.caption='概念示意'
        s.notes+='\n图像来源：AI 生成概念示意。\n生成提示词：'+s.art_prompt+'\n此图为概念示意，不作为论文实验结果或事实证据。'
        set_stage(pid,'art',65 + int(10*count/max(1,len(planned))),f'概念配图已完成 {count}/{len(planned)} 张')


async def _prepare_generation(pid, outline, source_texts, memory_ids, memories_text):
    pdir = presentation_dir(pid)
    expected = sum(s.layout == 'illustration' for s in outline.slides)
    meta = _read_meta(pid)
    meta.update(illustration_mode=outline.illustration_mode, planned_illustrations=expected,
                generated_illustrations=0)
    _atomic_write_json(pdir / 'meta.json', meta)
    if outline.illustration_mode == 'auto' and not expected:
        raise RuntimeError('Auto大纲没有规划概念图，已停止生成；请重新生成大纲。')
    if outline.illustration_mode == 'manual' and expected != outline.illustration_limit:
        raise RuntimeError(f'固定数量要求{outline.illustration_limit}张概念图，大纲数量不符，请重新生成大纲。')
    scenario = SCENARIOS[outline.scenario]
    set_stage(pid, "extract", 8)

    if memories_text is None:
        memories_text = _format_memories(await _memory_snippets(memory_ids or []))
    memories = memories_text

    # 1) 素材摘要
    joined = "\n\n".join(f"【素材：{name}】\n{text}" for name, text in source_texts if text.strip())
    digest = await _digest_source(joined) if joined.strip() else {}
    digest_text = _digest_text(digest)
    set_stage(pid, "digest", 25, f"素材要点 {len(digest_text)} 字")

    # 2) 组装规格（框架页由叙事结构自动插入）
    spec = _build_spec(outline, scenario.qa_profile)
    set_stage(pid, "content", 40, f"共 {len(spec.slides)} 页，分批撰写中")

    # 3) 内容填充
    original = joined + "\n" + (memories if memories != "（无）" else "")
    if len(original.strip()) < 200:
        raise RuntimeError("原文素材不足，请提供论文或详细进展记录。")
    warns = await _fill_content(spec, digest_text, memories, original, pid=pid)
    if sum(s.layout == 'illustration' for s in spec.slides) != expected:
        raise RuntimeError('概念配图页在内容核对中缺失，已停止导出；请调整大纲后重试。')
    planned_figures = [s for s in outline.slides if s.layout in FIGURE_LAYOUTS and s.figure]
    if planned_figures and not any(s.layout in FIGURE_LAYOUTS and s.figure for s in spec.slides):
        raise RuntimeError('论文图对应页面没有通过内容核对，已停止导出；请调整大纲后重试。')
    from .diagrams import layout_diagram
    for i, s in enumerate(spec.slides, 1):
        if s.layout == 'diagram':
            s.diagram = layout_diagram(s.diagram)
            s.caption = '依据论文内容重绘的关系示意'
    await _generate_concept_images(pid,pdir,spec,outline.illustration_limit,outline.illustration_mode)
    manifest_path = pdir / "figure-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    images = {im["file"]: im for im in manifest.get("images", [])}
    for s in spec.slides:
        if s.figure and s.layout != 'illustration':
            im = images.get(s.figure)
            if not im or not (pdir / ASSETS_DIRNAME / s.figure).is_file():
                raise RuntimeError(f"页面「{s.title}」缺少已选中的论文图，请重新选择配图。")
            s.caption = (s.caption if s.caption and len(s.caption) <= 60 else
                         (f"Fig. {im['figure_number']} · {s.title}" if im.get('figure_number') else s.title)[:60])
            if im.get('kind') == 'manual_image':
                s.source = f"用户提供截图：{im.get('source_document') or im.get('display_name', im.get('source',''))}"
                if im.get('page'): s.source += f" · p. {im['page']}"
                if im.get('figure_number'): s.source += f" · Fig. {im['figure_number']}"
            elif im.get('figure_number'):
                s.source = f"{im.get('source', '')} · p. {im.get('page', '')} · Fig. {im['figure_number']}"
            else:
                s.source = f"用户提供图片：{im.get('source') or s.figure}"
            s.notes += "\n原始图注：" + im.get("caption", "")
        elif s.evidence and s.layout != 'illustration':
            from .evidence import compact
            s.source = next((n for n, t in source_texts if compact(s.evidence[0]) in compact(t)),
                            "、".join(n for n, _ in source_texts) or "用户提供的进展记录")
        s.notes += "\n依据原文：\n" + "\n".join(s.evidence)
    warns += validate_deck_spec(spec)
    used = {s.figure for s in spec.slides if s.figure}
    hero = next((im for im in images.values() if im['file'] not in used
                 and .7 < im.get('width', 0) / max(im.get('height', 1), 1) < 1.6
                 and re.search(r'examples?|image patches|SAR images|optical images', im.get('caption', ''), re.I)), None)
    if hero and spec.design_style != 'classic':
        spec.slides[0].figure = hero['file']
        spec.slides[0].caption = (f"Fig. {hero['figure_number']}" if hero.get('figure_number') else '论文配图') + (f" · p. {hero['page']}" if hero.get('page') else '')
        spec.slides[0].notes += '\n封面来源：' + hero.get('source', '') + '\n' + hero.get('caption', '')
    elif spec.design_style != 'classic':
        cover_image = next((s for s in spec.slides if s.figure and s.layout in FIGURE_LAYOUTS), None)
        cover_image = cover_image or next((s for s in spec.slides if s.figure and s.layout == 'illustration'), None)
        if cover_image:
            spec.slides[0].figure = cover_image.figure
            spec.slides[0].caption = cover_image.caption
            spec.slides[0].notes += '\n封面复用正文配图：'+cover_image.source+'\n'+cover_image.notes
    forbidden = scan_forbidden_text(spec)
    if forbidden:
        raise RuntimeError("生成正文含占位或内部词汇，请修改大纲后重试：" + forbidden[0])
    set_stage(pid, "art", 76, "论文图、概念图与来源核对完成")
    return spec, warns


async def run_generation(pid: str, outline: Outline, source_texts: list[tuple[str, str]],
                         memory_ids: Optional[list[str]] = None, user_note: str = "",
                         memories_text: Optional[str] = None) -> None:
    from .. import ai_governance
    if ai_governance.CURRENT.get() is not None:
        return await _run_generation(pid, outline, source_texts, memory_ids, user_note, memories_text)
    meta = _read_meta(pid)
    task = {'id': pid}
    if meta.get('ai_budget'):
        task['ai_budget'] = meta['ai_budget']
    with ai_governance.task_scope(task):
        meta['ai_budget'] = task['ai_budget']
        _atomic_write_json(presentation_dir(pid) / 'meta.json', meta)
        try:
            return await _run_generation(pid, outline, source_texts, memory_ids, user_note, memories_text)
        finally:
            meta = _read_meta(pid)
            meta['ai_usage'] = ai_governance.summary(task_id=pid)
            ai_governance.finish_task({'id': pid, 'status': meta.get('status', 'unknown')}, 'ppt')
            _atomic_write_json(presentation_dir(pid) / 'meta.json', meta)


async def _run_generation(pid: str, outline: Outline, source_texts: list[tuple[str, str]],
                          memory_ids: Optional[list[str]] = None, user_note: str = "",
                          memories_text: Optional[str] = None) -> None:
    """后台任务：从确认后的大纲生成完整交付物。source_texts=[(文件名, 文本)]。"""
    pdir = presentation_dir(pid)
    try:
        if memories_text is None:
            memories_text = _format_memories(await _memory_snippets(memory_ids or []))
        inputs = {'schema': 1, 'outline': outline.model_dump(mode='json'), 'source_texts': source_texts,
                  'memory_ids': memory_ids or [], 'user_note': user_note, 'memories_text': memories_text}
        input_path = pdir / 'generation-input.json'
        if not input_path.exists(): _atomic_write_json(input_path, inputs)
        else:
            frozen = json.loads(input_path.read_text(encoding='utf-8'))
            if frozen.get('schema') != 1: raise ValueError('检查点版本不兼容')
            outline = Outline.model_validate(frozen['outline'])
            source_texts = frozen['source_texts']; memories_text = frozen.get('memories_text')
        signature = hashlib.sha256(input_path.read_bytes()).hexdigest()
        checkpoint_path = pdir / 'generation-checkpoint.json'
        checkpoint = json.loads(checkpoint_path.read_text(encoding='utf-8')) if checkpoint_path.exists() else {}
        if checkpoint and (checkpoint.get('schema') != 1 or checkpoint.get('input_sha256') != signature):
            raise RuntimeError('检查点与素材不匹配，请核对素材后新建任务，已保留原产物。')
        if checkpoint.get('spec'):
            spec = DeckSpec.model_validate(checkpoint['spec'])
            warns = checkpoint.get('warnings', [])
            if any(slide.figure and (not (pdir / ASSETS_DIRNAME / slide.figure).resolve().is_relative_to((pdir / ASSETS_DIRNAME).resolve()) or not (pdir / ASSETS_DIRNAME / slide.figure).is_file()) for slide in spec.slides):
                raise RuntimeError('检查点引用的配图缺失，请恢复配图文件后继续。')
        else:
            spec, warns = await _prepare_generation(pid, outline, source_texts, memory_ids, memories_text)
            checkpoint = {'schema': 1, 'input_sha256': signature, 'spec': spec.model_dump(mode='json'), 'warnings': warns}
            _atomic_write_json(checkpoint_path, checkpoint)
        scenario = SCENARIOS[outline.scenario]
        set_stage(pid, "write", 78, "调用渲染器生成 PPTX")

        # 4) Node 渲染
        deck = pdir / 'deck.pptx'
        rendered_hash = hashlib.sha256(deck.read_bytes()).hexdigest() if deck.exists() else None
        if not checkpoint.get('deck_sha256') or checkpoint['deck_sha256'] != rendered_hash:
            await asyncio.to_thread(_run_node_renderer, spec, pdir)
            checkpoint['deck_sha256'] = hashlib.sha256(deck.read_bytes()).hexdigest()
            checkpoint.pop('preview_sha256', None)
            _atomic_write_json(checkpoint_path, checkpoint)
        set_stage(pid, "render", 86)

        # 5) 预览渲染
        tools = detect_tools()
        montage_path = pdir / 'montage.png'
        preview_hash = hashlib.sha256(montage_path.read_bytes()).hexdigest() if montage_path.exists() else None
        if checkpoint.get('preview_sha256') and checkpoint['preview_sha256'] == preview_hash:
            montage = montage_path
        else:
            montage = await asyncio.to_thread(_render_previews, pdir, tools)
            if montage:
                checkpoint['preview_sha256'] = hashlib.sha256(montage.read_bytes()).hexdigest()
                _atomic_write_json(checkpoint_path, checkpoint)
        if montage is None:
            warns.append("未检测到 LibreOffice/poppler，已跳过预览图渲染（PPTX 本身不受影响）")
        set_stage(pid, "qa", 93)

        # 6) 确定性 QA
        report, qa_warns = await asyncio.to_thread(_run_qa, pdir, scenario.qa_profile)
        warns += qa_warns

        # 7) 元数据落盘
        errors = [i for i in (report.get("issues") or []) if i.get("severity") == "error"]
        if errors:
            raise RuntimeError(f"排版质检未通过（{len(errors)}项），请核对质量报告。")
        warnings_n = len(report.get("issues") or []) - len(errors)
        meta = _read_meta(pid)
        meta.update({
            "id": pid, "title": spec.title, "scenario": outline.scenario,
            "scenario_label": scenario.label, "page_count": len(spec.slides),
            "status": "done", "error": None, "failed_stage": None, "qa": {"errors": len(errors), "warnings": warnings_n,
                                     "profile": scenario.qa_profile},
            "has_preview": montage is not None, "finished_at": _dt.datetime.now().isoformat(timespec="seconds"),
            "warnings": warns[:20],
            "design_style": spec.design_style,
            "paper_figure_pages": sum(s.layout in FIGURE_LAYOUTS and bool(s.figure) for s in spec.slides),
            "diagram_files": [f'diagrams/{f.name}' for f in sorted((pdir / 'diagrams').glob('slide-*.svg'))],
            "generated_illustrations": sum(s.layout == 'illustration' for s in spec.slides),
        })
        _atomic_write_json(pdir / "meta.json", meta)
        set_stage(pid, "done", 100, f"完成：{len(spec.slides)} 页，QA 错误 {len(errors)} 个")
    except asyncio.CancelledError:
        meta = _read_meta(pid)
        meta.update(status='interrupted', error='任务中断，已保留检查点和完成的产物，可手动继续')
        _atomic_write_json(pdir / 'meta.json', meta)
        JOBS.pop(pid, None)
        raise
    except Exception as e:
        log.exception("PPT 生成任务 %s 异常", pid)
        _fail(pid, str(e))
        if isinstance(e, ContentCheckError):
            JOBS[pid]['content_report'] = e.report
        try:
            meta = _read_meta(pid)
            meta.update({"id": pid, "status": "failed", "error": str(e)[:400],
                         "pct": JOBS.get(pid,{}).get('pct',0), "failed_stage": JOBS.get(pid,{}).get('failed_stage'),
                         "finished_at": _dt.datetime.now().isoformat(timespec="seconds")})
            if isinstance(e, ContentCheckError):
                meta['content_report'] = e.report
            _atomic_write_json(pdir / "meta.json", meta)
        except Exception:
            pass


def _build_spec(outline: Outline, qa_profile: str) -> DeckSpec:
    """大纲 → 渲染规格：自动插入封面/提纲/章节页/结束页，内容页按 section 分组插入过渡页。"""
    now = _dt.datetime.now()
    spec = DeckSpec(
        scenario=outline.scenario, qa_profile=qa_profile, page_target=outline.page_target,
        theme=outline.theme,
        design_style=outline.design_style, paper_title=outline.paper_title, reference=outline.reference,
        title=outline.title, subtitle=outline.subtitle, author=outline.author,
        date=f"{now.year}年{now.month}月", sections=list(outline.sections),
    )
    sections = outline.sections
    # 按叙事板块给内容页编号（kicker 用 "一、板块名"）
    sec_no = {name: f"{['一','二','三','四','五','六','七','八'][i] if i < 8 else i + 1}、{name}"
              for i, name in enumerate(sections)}
    # 只有承载 ≥2 页内容的板块才值得插入过渡页，避免翻页噪音
    from collections import Counter
    sec_counts = Counter(s.section for s in outline.slides if s.section)
    current_section: str = ""
    spec.slides.append(DeckSlide(layout="cover", title=outline.title, subtitle=outline.subtitle))
    if sections:
        spec.slides.append(DeckSlide(layout="agenda", title="汇报提纲"))
    for s in outline.slides:
        if s.section and s.section != current_section and s.section in sections \
                and outline.page_target == 'long' and len(outline.slides) >= 16 and len(sections) > 2 and sec_counts.get(s.section, 0) >= 3:
            current_section = s.section
            spec.slides.append(DeckSlide(layout="section", title=s.section,
                                         kicker=s.section))
        kicker = sec_no.get(s.section, "") if s.section else ""
        spec.slides.append(DeckSlide(layout=s.layout, title=s.title, kicker=kicker,
                                     figure=s.figure, need=s.need, art_prompt=s.art_prompt,
                                     bullets=([s.core] if s.core else [])))
    spec.slides.append(DeckSlide(layout="closing", title="谢谢聆听",
                                 subtitle="敬请各位老师批评指正"))
    return spec


# ---------------------------------------------------------------------------
# 元数据
# ---------------------------------------------------------------------------

def _read_meta(pid: str) -> dict[str, Any]:
    path = presentation_dir(pid) / "meta.json"
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def list_presentations() -> list[dict[str, Any]]:
    root = _ppt_root()
    if not root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for child in sorted(root.iterdir(), reverse=True):
        if not child.is_dir() or child.name.startswith("_"):
            continue
        meta = _read_meta(child.name)
        if meta:
            outline = {}
            try:
                outline = json.loads((child / 'outline.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                pass
            meta.setdefault('illustration_mode', outline.get('illustration_mode', 'manual'))
            meta.setdefault('planned_illustrations', sum(s.get('layout') == 'illustration' for s in outline.get('slides', [])))
            if meta.get('status') == 'done' and meta['illustration_mode'] == 'auto' and not meta.get('generated_illustrations'):
                meta['illustration_warning'] = ('历史Auto大纲未安排概念配图，未调用生图接口；请使用新版Auto重新生成大纲。'
                    if not meta['planned_illustrations'] else '这份历史作品的概念配图没有完成，请重新生成并核对生图阶段的提示。')
            # 服务重启后残留的 running 状态修正
            if meta.get("status") == "running" and child.name not in JOBS:
                meta["status"] = "interrupted"
            meta['has_pptx'] = (child / 'deck.pptx').is_file()
            meta['can_resume'] = meta.get('status') in ('failed', 'interrupted') and (child / 'generation-input.json').is_file()
            out.append(meta)
    return out

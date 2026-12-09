"""Structured resume content and deterministic monochrome rendering.

All rendering uses escaped data and a fixed local stylesheet. No user HTML,
JavaScript, URL fetches, or model-generated layout is executed by PDF export.
"""
from __future__ import annotations

import asyncio
import html
import json
import os
import re
import shutil
import subprocess
from .external_programs import run_program
import sys
import tempfile
import threading
from urllib.parse import quote
from pathlib import Path

LABELS = {"intro": "项目简介", "work": "主要工作", "challenge": "技术难题", "results": "成果亮点", "stack": "技术栈"}
TITLES = {"education": "教育背景", "projects": "项目经历", "workExperience": "工作经历", "skills": "专业技能", "honors": "荣誉奖项", "summary": "个人简介"}
_PDF_SLOTS = threading.BoundedSemaphore(2)


def lines(text):
    return [re.sub(r"^[-•]\s*", "", t.strip()) for t in re.split(r"\n+|(?<=[。；])\s*", str(text or "")) if t.strip()]


def blocks_of(project):
    supplied = project.get("blocks")
    if isinstance(supplied, list):
        result = []
        seen = set()
        for b in supplied:
            if not isinstance(b, dict) or b.get("key") not in LABELS or b["key"] in seen:
                continue
            seen.add(b["key"])
            result.append({"key": b["key"], "label": str(b.get("label") or LABELS[b["key"]]),
                           "text": str(b.get("text") or ""), "visible": b.get("visible") is not False,
                           "locked": bool(b.get("locked")), "evidence": b.get("evidence") or []})
        for key in LABELS:
            if key not in seen:
                result.append({"key": key, "label": LABELS[key], "text": "", "visible": True, "locked": False})
        return result
    texts = {k: [] for k in LABELS}
    texts['intro'] = lines(project.get('briefIntroduction'))
    aliases = {v: k for k, v in LABELS.items()}
    aliases.update({'承担工作': 'work', '个人贡献': 'work', '结果': 'results', '成果': 'results'})
    current = 'work'
    for line in lines(project.get('description')):
        match = re.match(r'^(项目简介|主要工作|承担工作|个人贡献|技术难题|成果亮点|结果|成果|技术栈)[：:]\s*(.*)$', line)
        if match:
            current = aliases[match[1]]
            if match[2]:
                texts[current].append(match[2])
        else:
            texts[current].append(line)
    return [{'key': k, 'label': v, 'visible': True, 'locked': False, 'text': '\n'.join(texts[k])} for k, v in LABELS.items()]


_METRIC = re.compile(r'\d+(?:\.\d+)?\s*(?:%|％|ms\b|s\b|GB\b|MB\b|KB\b|秒|毫秒|分钟|小时|倍|万条|万次|条|次|个|项|组|篇|人|QPS\b|TPS\b)|(?:MAE|RMSE|MSE|R²|R2|F1|AUC|准确率|召回率|精确率|平均误差|误差|损失|吞吐量|样本量|测试样本数|覆盖率|mAP)\s*(?:为|是|=|:|：|达到)?\s*\d+(?:\.\d+)?', re.I | re.ASCII)


def project_missing(project):
    texts = {b['key']: b['text'].strip() if b['visible'] else '' for b in blocks_of(project)}
    missing = []
    if not str(project.get('projectName') or '').strip():
        missing.append('补充项目名称')
    role = str(project.get('role') or '').strip()
    if not role or re.fullmatch(r'参与|成员|学生|开发者|待补充', role):
        missing.append('补充本人负责的具体范围')
    if not re.search(r'实现|开发|设计|完成|负责|构建|处理|训练|评估|部署|优化|验证|解决|引入|编写|搭建|采用|分析|集成|测试', texts['work']):
        missing.append('补充具体工作与实现方法')
    results = [t for t in lines(texts['results']) if not re.search(r'待核实|预计|计划|目标|待验证|尚未|暂无', t)]
    if not any(_METRIC.search(t) for t in results):
        missing.append('补充已验证的量化成果（指标、样本量或交付数量及验证条件）')
    return missing


def first_person(text, key, name=''):
    if key in ('intro', 'stack'):
        return text
    result = []
    for line in lines(text):
        if name:
            line = re.sub(r'^((?:[0-9.年月日至~—–\-]+[，,]\s*)?)' + re.escape(name) + r'(?=以|负责|完成|独立|参与|主导|实现|提出|设计|构建)', r'\1本人', line)
        line = re.sub(r'^我(?=负责|完成|独立|参与|实现|提出|设计|构建)', '本人', line)
        if not re.match(r'^本人|^[0-9.年月日至~—–\-]+[，,]\s*本人', line):
            action = re.match(r'^(负责|完成|独立|参与|主导|实现|提出|设计|构建|开发|使用|采用|针对|通过|引入|训练|评估|部署|优化|验证|解决|编写|搭建|分析|集成|测试|交付|获得|发表)', line)
            prefix = '本人' if action else '本人验证：' if key == 'results' else '本人说明：'
            line = prefix + line
        result.append(line)
    return '\n'.join(result)


def prepare_output(source):
    """Non-destructive projection shared by PDF, Word and single-page planning."""
    data = json.loads(json.dumps(source, ensure_ascii=False))
    data['projects'] = [p for p in data.get('projects', []) if p.get('included') is not False and not project_missing(p)]
    career = data.get('career') or {}
    single = career.get('pageMode') == 'single'
    if single:
        ranked = recommend_projects(data['projects'], career.get('direction', 'ai-app'), career.get('jd', ''))
        # Use original_order, not ids: imported/legacy records can contain duplicate ids.
        count = career.get('singleProjectCount', 4)
        count = max(2, min(4, count)) if isinstance(count, int) and not isinstance(count, bool) else 4
        data['projects'] = [data['projects'][r['original_order']] for r in ranked[:count]]
    for p in data['projects']:
        p['blocks'] = blocks_of(p)
        for b in p['blocks']:
            b['text'] = first_person(b['text'], b['key'], (data.get('personalInfo') or {}).get('name', ''))
            if single:
                cap = 2 if b['key'] in ('work', 'results') else 99 if b['key'] == 'stack' else 1
                points = list(dict.fromkeys(lines(b['text'])))
                if b['key'] == 'results':
                    points.sort(key=lambda t: not bool(_METRIC.search(t) and not re.search(r'待核实|预计|计划|目标|待验证|尚未|暂无', t)))
                b['text'] = '\n'.join(points[:cap])
    for w in data.get('workExperience', []):
        w['description'] = first_person(w.get('description'), 'experience', (data.get('personalInfo') or {}).get('name', ''))
        if single:
            w['description'] = '\n'.join(list(dict.fromkeys(lines(w['description'])))[:2])
    if single:
        data['workExperience'] = data.get('workExperience', [])[:2]
        data['honors'] = data.get('honors', [])[:2]
        seen = set()
        data['skills'] = [s for s in data.get('skills', []) if s.get('skillName') not in seen and not seen.add(s.get('skillName'))][:6]
        data['summary'] = ''.join(lines(data.get('summary'))[:1])
    return data


def source_text(project):
    pieces = [project.get("projectName"), project.get("role"), project.get("briefIntroduction"),
              project.get("originalDescription"), project.get("description")]
    pieces.extend(b.get("text") for b in blocks_of(project))
    pieces.extend(s.get("text") for s in project.get("sources", []) if isinstance(s, dict))
    return "\n".join(dict.fromkeys(str(p).strip() for p in pieces if p and str(p).strip()))


def fallback(project, note="已按原文分项，未调用模型"):
    blocks = blocks_of(project)
    missing = project_missing(project)
    for key, message in (("challenge", "请补充技术难题与解决方法"), ("results", "请补充实际成果或验证结果")):
        if not any(b["key"] == key and b["text"].strip() for b in blocks):
            missing.append(message)
    return {"blocks": blocks, "role": str(project.get("role") or ""), "missing": missing, "warnings": [], "note": note}


def parse_json(text):
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.I).strip()
    try:
        return json.loads(text)
    except ValueError:
        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            return json.loads(match[0])
        raise ValueError("模型输出不是 JSON")


def validate_suggestion(raw, project, block_key=None):
    """Keep verified source quotations and reject newly invented metrics/ownership.

    Quotes establish traceability, not a proof of all paraphrased statements;
    the UI always presents model suggestions for human review.
    """
    if not isinstance(raw, dict) or not isinstance(raw.get("blocks"), list):
        raise ValueError("缺少结构化栏目")
    source = source_text(project)
    compact_source = re.sub(r"\s+", "", source)
    def metrics(text):
        return {re.sub(r'\s+', '', m).lower() for m in re.findall(r'\d+(?:\.\d+)?(?:\s*(?:%|％|ms|GB|MB|秒|毫秒|分钟|小时|倍|万|条|个))?', text, flags=re.I)}
    numbers = metrics(source)
    current = blocks_of(project)
    by_key = {b.get("key"): b for b in raw["blocks"] if isinstance(b, dict)}
    warnings = []
    for block in current:
        key = block["key"]
        if block["locked"] or (block_key and key != block_key) or key not in by_key:
            continue
        candidate = by_key[key]
        text = str(candidate.get("text") or "").strip()
        if not text:
            continue
        evidence = [str(q).strip() for q in candidate.get("evidence", []) if isinstance(q, str)
                    and len(re.sub(r"\s+", "", q)) >= 4 and re.sub(r"\s+", "", q) in compact_source]
        new_numbers = metrics(text) - numbers
        new_terms = [term for term in re.findall(r'[A-Za-z][A-Za-z0-9+#.-]*', text) if term.lower() not in source.lower()]
        unsupported_role = any(term in text and term not in source for term in ("独立", "主导", "负责人", "全栈", "从零"))
        if not evidence or new_numbers or new_terms or unsupported_role or len(text) > 2400:
            warnings.append(f"{LABELS[key]}建议缺少可核对依据，已保留原文")
            continue
        block["text"] = text
        block["evidence"] = list(dict.fromkeys(evidence))[:12]
    role = str(raw.get("role") or project.get("role") or "").strip()
    if role != str(project.get("role") or "").strip() and role and re.sub(r"\s+", "", role) not in compact_source:
        role = str(project.get("role") or "")
    missing = [str(x)[:160] for x in raw.get("missing", []) if isinstance(x, str)][:8]
    return {"blocks": current, "role": role, "missing": missing, "warnings": warnings,
            "note": "已生成基于材料的建议，请核对个人贡献与结果"}


async def structure_project(project, direction="ai-app", jd="", block_key=None):
    from .config import config
    from .llm.client import llm_client
    from .llm.prompts import RESUME_STRUCTURE_PROMPT
    cfg = config.get_llm_cfg()
    if not cfg.get("base_url") or not cfg.get("api_key"):
        return fallback(project, "模型未配置，已保留原文并按栏目整理")
    source = source_text(project)
    if not source.strip():
        return fallback(project, "暂无项目材料，请先填写真实经历")
    try:
        payload = {"direction": "算法工程" if direction == "algorithm" else "AI应用开发", "jd": str(jd)[:6000],
                   "source": source[:24000], "current_blocks": [{**b, 'text': b['text'][:2400], 'evidence': []} for b in blocks_of(project)], "only_block": block_key}
        raw = await llm_client.chat([{"role": "system", "content": RESUME_STRUCTURE_PROMPT},
                                     {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                                    temperature=0.2, max_tokens=3600)
        return validate_suggestion(parse_json(raw), project, block_key)
    except Exception:
        # No secrets or source content in logs; original facts remain usable.
        return fallback(project, "模型暂时未能生成有效建议，已保留原文，可重试")


async def structure_draft(draft, direction="ai-app", jd=""):
    copied = json.loads(json.dumps(draft, ensure_ascii=False))
    gate = asyncio.Semaphore(2)
    async def one(project):
        async with gate:
            result = await structure_project(project, direction, jd)
            project.setdefault("originalDescription", project.get("description") or "")
            project["blocks"] = result["blocks"]
            project["missing"] = result["missing"]
            project["generationNote"] = result["note"]
            if not project.get("role"):
                project["role"] = result["role"]
            project["missing"] = project_missing(project)
            project["included"] = not project['missing']
            return project
    projects = await asyncio.gather(*(one(p) for p in copied.get("projects", []) if isinstance(p, dict)))
    copied['projects'] = [p for p in projects if not p['missing']]
    copied['pendingProjects'] = [p for p in projects if p['missing']]
    return copied


def recommend_projects(projects, direction="ai-app", jd=""):
    terms = (["应用", "接口", "部署", "检索", "rag", "agent", "fastapi", "后端", "工程", "测试", "数据库", "系统", "api", "工作流"]
             if direction == "ai-app" else ["模型", "实验", "训练", "评估", "预测", "算法", "数据", "pytorch", "消融", "准确率"])
    jd_terms = set(re.findall(r"[a-z][a-z0-9+#.-]{1,}|[\u4e00-\u9fff]{2,}", str(jd).lower()))
    jd_terms.update(t for t in terms if t in str(jd).lower())
    ranked = []
    for order, project in enumerate(projects):
        if not isinstance(project, dict) or not str(project.get("projectName") or "").strip():
            continue
        text = '\n'.join([str(project.get('projectName') or ''), str(project.get('role') or ''), *(b['text'] for b in blocks_of(project))]).lower()
        hits = [t for t in terms if t in text]
        job_hits = [t for t in sorted(jd_terms) if t in text]
        blocks = blocks_of(project)
        complete = sum(bool(b["text"].strip()) for b in blocks if b['visible'] and b["key"] in ("work", "challenge", "results"))
        score = len(hits) + 2 * len(job_hits) + complete + bool(project.get("role"))
        reason = ("方向相关信息：" + "、".join(hits[:4])) if hits else "方向关键词较少，按已有贡献与成果信息排序"
        if job_hits:
            reason += "；JD匹配：" + "、".join(job_hits[:3])
        ranked.append({"id": project.get("id"), "title": project["projectName"], "reason": reason,
                       "score": score, "original_order": order, 'missing': project_missing(project)})
    ranked.sort(key=lambda r: (-r["score"], r["original_order"]))
    ready_count = 0
    for item in ranked:
        item['selected'] = not item['missing'] and ready_count < 3
        if not item['missing']:
            ready_count += 1
    return ranked


def month(value):
    return re.sub(r"^(\d{4})[-/.](\d{1,2}).*$", lambda m: f"{m[1]}.{int(m[2]):02d}", str(value or ""))


def date_range(item):
    if not item.get("startDate") and not item.get("endDate"):
        return ""
    return f"{month(item.get('startDate')) or '-'} - {month(item.get('endDate')) or '至今'}"


def esc(value):
    return html.escape(str(value or ""))


def emphasis(value):
    return "".join(f"<strong>{esc(p)}</strong>" if re.match(r"^\d", p) else esc(p)
                   for p in re.split(r"(\d+(?:\.\d+)?(?:%|％|ms|秒|个|条|倍|万|GB|MB)?)", str(value)))


def render_html(data, variant=None):
    data = prepare_output(data)
    if variant is None:
        selected = str((data.get('resumeSetting') or {}).get('currentTemplate') or 'pro-standard').removeprefix('pro-')
        variant = selected if selected in ('standard', 'project', 'compact', 'reference') else 'standard'
    if variant not in ("standard", "project", "compact", "reference"):
        raise ValueError("未知专业版式")
    from .resume_layout import personal_fields, custom_sections, section_order, section_options, reference_blocks
    reference = variant == 'reference'
    assets = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "frontend" / "assets"
    css = (assets / "resume-professional.css").read_text(encoding="utf-8")
    pads = {"standard": (46, 52), "project": (38, 48), "compact": (34, 44), "reference": (34, 26)}
    top, side = pads[variant]
    from .resume_appearance import accent_color, avatar_bytes
    import base64
    single = (data.get('career') or {}).get('pageMode') == 'single'
    accent = accent_color((data.get('resumeSetting') or {}).get('singleAccent'))
    portrait = avatar_bytes({**data, 'resumeSetting': {**(data.get('resumeSetting') or {}), 'currentTemplate':f'pro-{variant}'}})
    css += f"\n@media print {{ @page {{ size:A4; margin:{top / 96 * 25.4:.5f}mm {side / 96 * 25.4:.5f}mm; }} .pro-resume {{ width:auto; min-height:0; padding:0 !important; }} }}"
    if single and not reference:
        # A zero-margin page lets the narrow bands reach the paper edge. Keep
        # spacing inside the A4 article; negative fixed offsets add blank pages.
        css += f'\n@media print {{ @page {{ margin:0; }} .pro-resume.pro-single {{ width:210mm; min-height:297mm; padding:{top}px {side}px !important; }} .pro-resume.pro-single::before,.pro-resume.pro-single::after {{ display:block; position:absolute; left:0; right:0; }} }}'
    pi = data.get("personalInfo") or {}
    direction = (data.get("career") or {}).get("direction", "ai-app")
    position = pi.get("applicationPosition") or ("算法工程" if direction == "algorithm" else "AI 应用开发")
    contacts = [pi.get("phone"), pi.get("email"), pi.get("website"), " · ".join(str(x) for x in (pi.get("university"), pi.get("major")) if x)]
    def contact(c):
        url = str(c) if re.match(r'^https?://', str(c), flags=re.I) else 'mailto:' + quote(str(c)) if c == pi.get('email') and '@' in str(c) else None
        return f'<span><a href="{esc(url)}">{esc(c)}</a></span>' if url else f'<span>{esc(c)}</span>'
    appearance = f' class="pro-resume pro-{variant} pro-single" style="--pro-accent:{accent}"' if single else f' class="pro-resume pro-{variant}"'
    avatar = f'<img class="pro-avatar" alt="简历头像" src="data:image/png;base64,{base64.b64encode(portrait).decode()}" />' if portrait else ''
    parts = [f'<article{appearance}><header class="pro-header"><div class="pro-identity"><h1>{esc(pi.get("name") or "姓名")}</h1><p class="pro-position">{esc(position)}</p></div><div class="pro-contact">',
             "".join(contact(c) for c in contacts if c), f"</div>{avatar}</header>"]
    if reference:
        fields = personal_fields(data)
        info_title, info_visible = section_options(data, 'personalInfo', '基本信息')
        info = ('<h2><span>' + esc(info_title) + '</span></h2><div class="ref-info-grid">' + ''.join(
            f'<p data-field="{key}"><b>{label}：</b>{esc(value)}</p>' for key, label, value in fields) + '</div>') if fields and info_visible else ''
        parts = [f'<article class="pro-resume pro-reference{ " pro-single" if single else ""}" style="--pro-accent:{accent}"><header class="ref-header"><div class="ref-name"><h1>{esc(pi.get("name") or "姓名")}</h1></div><div class="ref-details{ " ref-has-avatar" if portrait else ""}"><div class="ref-info">{info}</div>{avatar}</div></header>']
    def entry_head(title, role="", date=""):
        return f'<div class="pro-entry-head"><h3>{esc(title)}' + (f'<span class="pro-role">{esc(role)}</span>' if role else '') + f'</h3><time>{esc(date)}</time></div>'
    def bullet_list(text, bold=False):
        return "<ul>" + "".join(f"<li>{emphasis(t) if bold else esc(t)}</li>" for t in lines(text)) + "</ul>"
    order = section_order(data)
    custom = custom_sections(data)
    seen = set()
    for key in order:
        if key not in TITLES and key not in custom or key in seen:
            continue
        seen.add(key)
        title, visible = section_options(data, key, TITLES.get(key, '补充经历'))
        if not visible:
            continue
        body = []
        if key == "projects":
            for p in data.get(key, []):
                if p.get("included") is False or not str(p.get("projectName") or "").strip():
                    continue
                body.append('<div class="pro-project pro-entry">' + entry_head(p["projectName"], p.get("role"), date_range(p)))
                for b in reference_blocks(p) if reference else blocks_of(p):
                    if not b["visible"] or not b["text"].strip():
                        continue
                    body.append(f'<div class="pro-block pro-block-{b["key"]}">')
                    if b["key"] in ("intro", "stack") or reference and b['key'] == 'results':
                        body.append(f'<p><b class="pro-label">{esc(b["label"])}：</b>{esc(b["text"])}</p>')
                    else:
                        body.append(f'<h4>{esc(b["label"])}{ "：" if reference else ""}</h4>' + bullet_list(b["text"], True))
                    body.append("</div>")
                body.append("</div>")
        elif key in ("education", "workExperience", "honors"):
            field = {"education": "school", "workExperience": "company", "honors": "honorName"}[key]
            for item in data.get(key, []):
                if not str(item.get(field) or "").strip():
                    continue
                role = " · ".join(str(x) for x in (item.get("degree"), item.get("major")) if x) if key == "education" else item.get("position") if key == "workExperience" else ""
                body.append('<div class="pro-entry">' + entry_head(item[field], role, month(item.get("date")) if key == "honors" else date_range(item)))
                if key == "workExperience":
                    body.append(bullet_list(item.get("description")))
                elif key == "education" and item.get("description"):
                    body.append(bullet_list(item['description']))
                elif key == "honors" and item.get("description"):
                    body.append(bullet_list(item['description']) if reference else f'<p>{esc(item["description"])}</p>')
                body.append("</div>")
        elif key == "skills":
            skills = [s.get("skillName") for s in data.get(key, []) if str(s.get("skillName") or "").strip()]
            if skills:
                body.append('<ul class="pro-skills">' + "".join(f"<li>{esc(s)}</li>" for s in skills) + "</ul>")
        elif key == "summary" and str(data.get("summary") or "").strip():
            body.append(f'<p>{esc(data["summary"])}</p>')
        elif key in custom:
            for item in custom[key].get('items') or []:
                if not any(str(item.get(f) or '').strip() for f in ('title', 'description')):
                    continue
                body.append('<div class="pro-entry">' + entry_head(item.get('title'), '', month(item.get('date'))) + bullet_list(item.get('description')) + '</div>')
        if body:
            parts.append(f'<section class="pro-section" data-section="{esc(key)}"><h2><span>{esc(title)}</span></h2>' + "".join(body) + "</section>")
    parts.append("</article>")
    return '<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'"><style>' + css + "</style></head><body>" + "".join(parts) + "</body></html>"


def find_browser():
    paths = []
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            paths += [Path(base) / "Microsoft/Edge/Application/msedge.exe", Path(base) / "Google/Chrome/Application/chrome.exe"]
    paths += [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    for executable in ("chromium", "chromium-browser", "google-chrome", "microsoft-edge"):
        found = shutil.which(executable)
        if found:
            paths.append(Path(found))
    return next((str(p) for p in paths if p.is_file()), None)


def export_pdf(data, variant=None):
    browser = find_browser()
    if not browser:
        raise RuntimeError("可搜索 PDF 导出需要本机安装 Microsoft Edge 或 Google Chrome")
    document = render_html(data, variant)
    if not _PDF_SLOTS.acquire(blocking=False):
        raise RuntimeError("正在导出其他 PDF，请稍后重试")
    try:
        with tempfile.TemporaryDirectory(prefix="pm-resume-pdf-") as folder:
            root = Path(folder)
            source, target = root / "resume.html", root / "resume.pdf"
            source.write_text(document, encoding="utf-8")
            flags = [browser, "--headless", "--disable-gpu", "--disable-background-networking", "--disable-extensions", "--disable-sync",
                     "--no-first-run", "--no-default-browser-check", "--no-pdf-header-footer", f"--user-data-dir={root / 'profile'}", f"--print-to-pdf={target}", source.as_uri()]
            result = run_program(flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=50,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            if result.returncode or not target.is_file():
                raise RuntimeError("浏览器未能完成 PDF 导出，请重试")
            payload = target.read_bytes()
            if not payload.startswith(b"%PDF-"):
                raise RuntimeError("PDF 导出结果无效，请重试")
            if (data.get('career') or {}).get('pageMode') == 'single':
                import io
                from pypdf import PdfReader
                if len(PdfReader(io.BytesIO(payload)).pages) != 1:
                    raise ValueError('单页内容仍超过一页，请减少要点或项目、选择紧凑版式，或切换多页模式；未缩小字体或截断内容')
            return payload
    finally:
        _PDF_SLOTS.release()

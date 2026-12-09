"""Deterministic evidence checks before exporting academic claims."""
from __future__ import annotations

import re
import unicodedata
from .spec import DeckSlide


def compact(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    text = re.sub(r"-(?:\s*\n\s*|\s*$)", "", text)
    return re.sub(r"\s+", "", text).lower()


def evidence_catalog(original: str) -> dict[str, str]:
    """Use server-owned excerpts so model paraphrases cannot become quotations."""
    # Exclude the bibliography from the model context, keeping the scientific
    # discussion and outlook instead of losing them to head/tail truncation.
    body = re.split(r"\n\s*REFERENCES\s*\n", original, maxsplit=1)[0]
    chunks = [body[i:i + 1200] for i in range(0, len(body), 1000)]
    return {f"E{i:03d}": value for i, value in enumerate(chunks) if len(value.strip()) >= 12}


def resolve_evidence(item: dict, catalog: dict[str, str]) -> dict:
    ids = item.get("evidence_ids")
    if ids is None:
        return item  # legacy structured content with exact quotations
    if isinstance(ids, list):
        ids = [k.strip().upper() if isinstance(k, str) else k for k in ids]
    if not isinstance(ids, list) or not ids or any(not isinstance(k, str) or k not in catalog for k in ids):
        raise ValueError("evidence_ids 必须选择已提供的原文编号")
    return {**item, "evidence": [catalog[k] for k in ids]}


def fit_explanations(item: dict, layout: str = '') -> dict:
    """Keep complete long explanations in notes; display intact short clauses."""
    result = dict(item)
    notes = [str(item.get('notes') or '')]
    for field, budget in [('cards', 55), ('cols', 80), ('steps', 35)]:
        groups = []
        for entry in item.get(field) or []:
            value = dict(entry)
            body = str(value.get('body', ''))
            if len(body) > budget:
                clauses = [v.strip() for v in re.split(r'(?<=[。！？；，])|\n', body) if v.strip()]
                short = ''
                for clause in clauses:
                    if len(short + clause) > budget:
                        break
                    short += clause
                # Do not cut a sentence in the middle just to pass a limit.
                if short:
                    notes.append(str(value.get('head', '')) + '：' + body)
                    value['body'] = short.rstrip('，；')
            groups.append(value)
        if groups:
            result[field] = groups
    limits = {'bullets': (3, 65), 'figureLeft': (2, 42), 'figureRight': (2, 42),
              'figureTop': (1, 35), 'illustration': (2, 42)}
    if layout in limits:
        count, budget = limits[layout]
        bullets = []
        for body in item.get('bullets') or []:
            short = body
            if len(body) > budget:
                clauses = [v.strip() for v in re.split(r'(?<=[。！？；，])|\n', body) if v.strip()]
                short = ''
                for clause in clauses:
                    if len(short + clause) > budget: break
                    short += clause
                short = short.rstrip('，；') if short else body
            if len(bullets) < count:
                bullets.append(short)
                if short != body: notes.append('完整解读：' + body)
            else:
                notes.append('补充解读：' + body)
        result['bullets'] = bullets
    result['notes'] = '\n'.join(v for v in notes if v)
    return result


def visible_text(slide: DeckSlide) -> str:
    pieces = [slide.title, slide.emphasis, slide.quote_text] + slide.bullets + slide.conclusions
    for group in slide.cols + slide.cards + slide.steps:
        pieces += [group.get("head", ""), group.get("body", "")]
    if slide.diagram:
        pieces += [str(n.get('label', '')) for n in slide.diagram.get('nodes', []) if isinstance(n, dict)]
    if slide.table:
        pieces += [str(v) for v in slide.table.get("headers", [])]
        pieces += [str(v) for row in slide.table.get("rows", []) for v in row]
    return " ".join(pieces)


def numeric_tokens(text: str) -> set[str]:
    from decimal import Decimal, InvalidOperation
    # PDF text often contains full-width decimal points and line breaks around
    # them. Normalize punctuation without joining arbitrary table columns.
    text = unicodedata.normalize('NFKC', text)
    text = re.sub(r'(?<=\d)\s*\.\s*(?=\d)', '.', text)
    values = set()
    for v in re.findall(r"(?<![A-Za-z\d])\d+(?:[.,]\d+)*", text):
        try:
            values.add(str(Decimal(v.replace(",", "")).normalize()))
        except InvalidOperation:
            values.add(v)
    return values


def check_slide(slide: DeckSlide, original: str) -> list[str]:
    errors = []
    quotes = [q for q in slide.evidence if len(compact(q)) >= 12]
    if not quotes or any(compact(q) not in compact(original) for q in quotes):
        errors.append("缺少可在原文核对的直接引文")
    required = {"bullets": slide.bullets, "twoCol": slide.cols, "cards3": slide.cards,
                "flow": slide.steps, "table": (slide.table or {}).get("rows"),
                "chart": (slide.chart or {}).get("series"), "quote": slide.quote_text,
                "conclusion": slide.conclusions or slide.bullets}
    if slide.layout in required and not required[slide.layout]:
        errors.append("缺少该版式所需的真实内容")
    if slide.layout == "chart":
        from .spec import _normalize_chart
        if _normalize_chart(slide.chart) is None:
            errors.append("图表值必须完整且为有限数字，不能补零或使用空值")
    if slide.layout == 'diagram':
        from .diagrams import validate_diagram
        try:
            validate_diagram(slide.diagram)
        except ValueError as e:
            errors.append(str(e))
    if slide.layout == 'illustration' and not slide.bullets:
        errors.append('概念配图页仍需原文支持的说明')
    if slide.layout == "figureTop" and len(slide.bullets) > 1:
        errors.append("横向大图页仅保留一句结论，其他解读移入讲解备注")
    if slide.layout in {"figureLeft", "figureRight"} and (len(slide.bullets) > 2 or any(len(b) > 42 for b in slide.bullets)):
        errors.append("侧栏解读最多两条短句，请缩短文字并将详细分析移入备注")
    if slide.layout == "bullets" and (len(slide.bullets) > 3 or any(len(b) > 65 for b in slide.bullets)):
        errors.append("正文页最多三条精炼要点，请把长段落移入讲解备注")
    if slide.layout == "cards3" and any(len(c.get('body', '')) > 55 for c in slide.cards):
        errors.append("三栏正文需缩短至55字内，详细解释移入讲解备注")
    if slide.table and len(slide.table.get('rows', [])) > 6:
        errors.append("表格超过六行，请拆分页面，避免截断证据")
    content = visible_text(slide)
    if any(t in content for t in ["待补充", "概述性内容", "核心指标结果支持所提方法", "数据表现", "XXX", "TBD"]):
        errors.append("正文包含占位或通用兜底内容")
    numbers = numeric_tokens(content)
    if slide.chart:
        numbers |= numeric_tokens(" ".join(str(v) for s in slide.chart.get("series", []) for v in s.get("values", [])))
    missing = numbers - numeric_tokens(" ".join(quotes))
    if missing:
        errors.append("以下数字没有本页引文依据：" + "、".join(sorted(missing)))
    return errors


def issue_details(errors: list[str]) -> list[dict[str, str]]:
    """Keep factual, content and layout failures distinct in repair/reporting."""
    result = []
    for reason in errors:
        if reason.startswith(('缺少可在原文', '以下数字', 'evidence_ids')):
            category = 'evidence'
        elif reason.startswith(('横向大图页', '侧栏解读', '正文页最多', '三栏正文', '表格超过')):
            category = 'layout'
        else:
            category = 'content'
        result.append({'category': category, 'reason': reason})
    return result

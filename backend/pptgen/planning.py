"""Conservative recovery for Auto outlines which omit conceptual illustrations."""
import re

from .spec import Outline, OutlineSlide
from ..llm.prompts import PPT_CONCEPT_FALLBACK_PROMPT


def add_auto_concept(outline: Outline, body_limit: int) -> bool:
    """Reuse a method topic, preserving figures and results and the page budget."""
    candidates = [s for s in outline.slides if s.core.strip()
                  and re.search(r'方法|原理|框架|流程|模型|结构|method|architecture|pipeline', s.title, re.I)
                  and not re.search(r'结果|实验|性能|比较|对比|result|experiment|benchmark', s.title, re.I)]
    if not candidates:
        return False
    if len(outline.slides) >= body_limit:
        candidates = [s for s in candidates if not s.figure and s.layout in {'bullets', 'twoCol', 'cards3'}]
        if not candidates:
            return False
        anchor = candidates[0]
        anchor.layout = 'illustration'
        anchor.art_prompt = PPT_CONCEPT_FALLBACK_PROMPT.format(title=anchor.title, core=anchor.core)
    else:
        anchor = candidates[0]
        index = outline.slides.index(anchor)
        outline.slides.insert(index + 1, OutlineSlide(
            title=anchor.title + ' · 概念示意', section=anchor.section,
            core=anchor.core, layout='illustration',
            art_prompt=PPT_CONCEPT_FALLBACK_PROMPT.format(title=anchor.title, core=anchor.core)))
    return True


def repair_fixed_outline(outline: Outline, target: int, body_limit: int):
    """Recover a missing fixed image count and excess text pages transactionally.

    Preserve figure/result/diagram pages and every merged core. No repeated
    concepts are invented to fill a quota; a distinct method topic is required.
    """
    concepts = [s for s in outline.slides if s.layout == 'illustration' and not s.figure]
    if target <= 0 or len(concepts) > target:
        return None
    candidate = outline.model_copy(deep=True)
    method = re.compile(r'方法|原理|框架|流程|模型|结构|特征|融合|训练|推理|检索|编码|网络|检测|识别|method|architecture|pipeline|CNN|Transformer|GNN', re.I)
    results = re.compile(r'结果|实验|性能|比较|对比|消融|评测|评估|基准|数据集|指标|精度|准确|result|experiment|benchmark|evaluation|ablation|dataset|metric|accuracy', re.I)
    topics = [s for s in candidate.slides if s.core.strip() and method.search(s.title)
              and not results.search(s.title) and s.layout not in {'illustration', 'chart', 'table'}]
    missing = target - len(concepts)
    converted = 0
    used = {s.core for s in concepts}
    for slide in topics:
        if not missing:
            break
        if slide.core in used or slide.figure or slide.layout not in {'bullets', 'twoCol', 'cards3'}:
            continue
        slide.layout = 'illustration'
        slide.art_prompt = PPT_CONCEPT_FALLBACK_PROMPT.format(title=slide.title, core=slide.core)
        missing -= 1
        converted += 1
        used.add(slide.core)

    # Reserve slots for concepts that must sit beside protected method figures.
    merges = 0
    while len(candidate.slides) > body_limit - missing:
        text = [(i, s) for i, s in enumerate(candidate.slides)
                if s.layout in {'bullets', 'twoCol', 'cards3'} and not s.figure
                and s.core.strip() and not results.search(s.title)]
        pairs = [(j-i, i, j) for n, (i, a) in enumerate(text) for j, b in text[n+1:]
                 if a.section == b.section and len(a.core) + len(b.core) <= 1800]
        if not pairs:
            return None
        _, i, j = min(pairs)
        a, b = candidate.slides[i], candidate.slides[j]
        a.core = f'【{a.title}】\n{a.core}\n\n【{b.title}】\n{b.core}'
        a.title = f'{a.title} / {b.title}'
        a.need = '\n'.join(v for v in (a.need, b.need) if v)
        a.layout = 'bullets'
        del candidate.slides[j]
        merges += 1

    added = 0
    used = {s.core for s in candidate.slides if s.layout == 'illustration' and not s.figure}
    for topic in topics:
        if not missing:
            break
        if topic.core in used:
            continue
        slide = OutlineSlide(title=topic.title + ' · 概念示意', section=topic.section,
            core=topic.core, layout='illustration',
            art_prompt=PPT_CONCEPT_FALLBACK_PROMPT.format(title=topic.title, core=topic.core))
        # Topics may have been merged; keep an intact topic beside its source.
        index = next((i+1 for i,s in enumerate(candidate.slides) if s is topic), len(candidate.slides))
        candidate.slides.insert(index, slide)
        used.add(topic.core)
        missing -= 1
        added += 1
    if missing or len(candidate.slides) > body_limit:
        return None
    notes = []
    if converted or added:
        notes.append(f'已按固定{target}张概念图调整方法主题（转换{converted}页、补充{added}页）；生成时仍核对原文证据。')
    if merges:
        notes.append(f'已合并{merges}组同章节文字页，保留原有核心信息，正文控制在{body_limit}页内。')
    return candidate, notes

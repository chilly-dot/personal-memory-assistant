"""学术PPT场景预设、版式注册表与生成规格校验。

场景-叙事顺序映射自 scholar-ppt-cn references/hidden_narrative_presets.md；
版式注册表是 fallback_layout_archetype_library.md 中可直接由渲染器落地的子集；
QA profile 映射自 qa_pptx.QA_PROFILES。
"""
from __future__ import annotations

import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

# ---------------------------------------------------------------------------
# 场景预设（叙事顺序 + 页数 + QA profile）
# ---------------------------------------------------------------------------

class Scenario(BaseModel):
    id: str
    label: str
    narrative: list[str]
    qa_profile: str
    default_pages: str  # "short" | "medium" | "long"

SCENARIOS: dict[str, Scenario] = {
    "literature": Scenario(
        id="literature",
        label="文献汇报 / 读书报告",
        narrative=[
            "封面", "汇报地图（本次汇报结构总览）", "研究背景", "研究缺口 / 问题",
            "目标与贡献", "材料与方法", "结果 / 证据链", "讨论 / 机制解释",
            "结论", "结束页",
        ],
        qa_profile="group-meeting",
        default_pages="medium",
    ),
    "defense": Scenario(
        id="defense",
        label="开题 / 毕业答辩",
        narrative=[
            "封面", "汇报提纲", "研究背景与意义", "研究现状", "研究缺口 / 科学问题",
            "研究目标与内容", "技术路线 / 数据 / 方法", "主要结果（按章节顺序）",
            "综合讨论", "结论与展望", "致谢 / 结束页",
        ],
        qa_profile="defense",
        default_pages="long",
    ),
    "progress": Scenario(
        id="progress",
        label="研究进展 / 组会汇报",
        narrative=[
            "封面", "进展总览", "研究问题 / 目标", "已完成工作", "关键结果",
            "当前问题", "下一步计划", "需要的支持 / 讨论", "结束页",
        ],
        qa_profile="group-meeting",
        default_pages="short",
    ),
    "conference": Scenario(
        id="conference",
        label="学术会议报告",
        narrative=[
            "封面", "研究背景", "科学问题", "方法概要", "主要结果",
            "机制 / 讨论", "结论", "结束页",
        ],
        qa_profile="conference",
        default_pages="short",
    ),
    "general": Scenario(
        id="general",
        label="课程 / 通识报告",
        narrative=[
            "封面", "背景导入", "核心问题", "主要内容一", "主要内容二",
            "主要内容三", "总结", "结束页",
        ],
        qa_profile="classroom",
        default_pages="medium",
    ),
}

PAGE_TARGETS: dict[str, tuple[int, int]] = {
    "short": (10, 14),
    "medium": (15, 20),
    "long": (21, 26),
}

# ---------------------------------------------------------------------------
# 主题注册表（视觉 DNA，deck_renderer.js 内有同构 JS 版本；色值双方保持一致）
# ---------------------------------------------------------------------------

THEMES: dict[str, dict[str, Any]] = {
    "deep-blue": {
        "label": "学术蓝 · 清晰投影",
        "bg": "F7F9FC", "surface": "FFFFFF", "primary": "0B2A4A", "primaryDark": "071D33",
        "accent": "C9A227", "accentSoft": "F0E7C8", "ink": "17222E", "body": "2E3A46",
        "muted": "6B7A8C", "line": "D8E0EA", "rowAlt": "F2F5FA",
        "title_font": "Microsoft YaHei", "body_font": "Microsoft YaHei",
        "chart_colors": ["0B2A4A", "C9A227", "5B9BD5", "6FAE4E", "B85C38"],
    },
    "ivory": {
        "label": "期刊素白 · 墨蓝与酒红（推荐）",
        "bg": "FEFEFD", "surface": "FFFFFF", "primary": "1C1C1C", "primaryDark": "000000",
        "accent": "9E2B25", "accentSoft": "F3E3E1", "ink": "141414", "body": "2B2B2B",
        "muted": "6A6A66", "line": "DBDAD2", "rowAlt": "F7F6F1",
        "title_font": "Microsoft YaHei", "body_font": "Microsoft YaHei",
        "chart_colors": ["9E2B25", "1C1C1C", "6B7A8C", "C9A227", "4E7A63"],
    },
    "dark-tech": {
        "label": "深空科技 · 暗色高对比",
        "bg": "0E1621", "surface": "16222F", "primary": "3FC1E0", "primaryDark": "0A141E",
        "accent": "3FC1E0", "accentSoft": "1D3444", "ink": "EAF2F8", "body": "C9D6E2",
        "muted": "8FA3B5", "line": "2A3B4C", "rowAlt": "1B2938",
        "title_font": "Microsoft YaHei", "body_font": "Microsoft YaHei",
        "chart_colors": ["3FC1E0", "FFC94D", "8BD98D", "FF8A6B", "9E8CFF"],
    },
}


def normalize_theme(theme: str) -> str:
    return theme if theme in THEMES else "ivory"

# ---------------------------------------------------------------------------
# 版式注册表（渲染器 deck_renderer.js 同步支持）
# ---------------------------------------------------------------------------

# 每个版式：中文名 + 必填字段说明（给大纲/内容 prompt 用）
LAYOUTS: dict[str, str] = {
    "bullets": "要点页：标题 + 3~6条要点（通用内容页，最安全）",
    "twoCol": "两栏对比页：左右两个板块，各含小标题+正文（对比/已知vs未知）",
    "cards3": "三栏页：平面排版的三组短标题与正文（贡献/问题/结论分点）",
    "flow": "流程页：3~5个横向步骤，各含短标题+一句说明（技术路线/方法流程）",
    "diagram": "结构图：原文支持的流程/分类关系，2~10个节点及有向连接（可编辑并导出SVG）",
    "illustration": "概念配图：仅用户启用生图时可用，辅助理解，不用于实验数据或证据",
    "table": "表格页：表头+行（指标对比/数据汇总，行数≤6）",
    "chart": "图表页：可编辑原生图表（柱状/折线，数据必须来自素材）",
    "figureLeft": "图左文右：图片在左，右侧解读要点",
    "figureRight": "图右文左：图片在右，左侧解读要点",
    "figureTop": "图上文下：图片横贯上方，下方解读要点",
    "quote": "引文页：一句关键论断/原文引用 + 出处",
    "conclusion": "结论页：2~4条编号结论，重要术语用 **关键词** 强调",
}
FIGURE_LAYOUTS = {"figureLeft", "figureRight", "figureTop"}
# 渲染器支持的版式（含框架页）
RENDERER_LAYOUTS = set(LAYOUTS) | {"cover", "agenda", "section", "closing"}

# 大纲阶段允许 LLM 选择的版式（框架页由叙事结构自动生成）
OUTLINE_LAYOUTS = list(LAYOUTS)

# ---------------------------------------------------------------------------
# Pydantic 模型：大纲（用户可编辑）与最终渲染规格
# ---------------------------------------------------------------------------

class OutlineSlide(BaseModel):
    title: str = ""
    layout: str = "bullets"
    section: str = ""
    core: str = ""          # 本页核心信息（内容生成阶段的依据）
    need: str = ""          # 素材需求备注（可选，如"需要系统架构图"）
    figure: str = ""        # 预分配图片资产文件名（可选）
    art_prompt: str = ""

    @field_validator("layout")
    @classmethod
    def _known_layout(cls, v: str) -> str:
        v = (v or "").strip()
        return v if v in OUTLINE_LAYOUTS else "bullets"


class Outline(BaseModel):
    scenario: str
    page_target: str = "medium"
    theme: str = "ivory"
    design_style: str = "editorial"
    illustration_limit: int = Field(default=0, ge=0, le=10)
    illustration_mode: Literal['manual', 'auto'] = 'manual'
    paper_title: str = ""
    reference: str = ""
    title: str = ""
    subtitle: str = ""
    author: str = ""
    sections: list[str] = Field(default_factory=list)
    slides: list[OutlineSlide] = Field(default_factory=list)

    def normalized(self) -> "Outline":
        """修复场景/版式/章节引用，保证下游可用。"""
        if self.scenario not in SCENARIOS:
            self.scenario = "literature"
        if self.page_target not in PAGE_TARGETS:
            self.page_target = SCENARIOS[self.scenario].default_pages
        self.theme = normalize_theme(self.theme)
        known = set(self.sections)
        for s in self.slides:
            if s.section and s.section not in known:
                s.section = ""
        return self


class DeckSlide(BaseModel):
    """最终渲染规格的一页。字段按 layout 取用，未用的忽略。"""
    layout: str = "bullets"
    title: str = ""
    subtitle: str = ""
    source: str = ""
    notes: str = ""
    evidence: list[str] = Field(default_factory=list)
    need: str = ""
    kicker: str = ""                    # 标题左侧小节标记，如 "一、研究背景"
    bullets: list[str] = Field(default_factory=list)
    emphasis: str = ""                  # 强调条文字（可选）
    cols: list[dict[str, str]] = Field(default_factory=list)      # twoCol: [{head,body}]
    cards: list[dict[str, str]] = Field(default_factory=list)     # cards3: [{head,body}]
    steps: list[dict[str, str]] = Field(default_factory=list)     # flow: [{head,body}]
    table: Optional[dict[str, Any]] = None                        # {headers:[], rows:[[]]}
    chart: Optional[dict[str, Any]] = None                        # {type,categories,series}
    figure: str = ""                    # 资产文件名（assets/ 下必须存在）
    caption: str = ""
    quote_text: str = ""
    quote_source: str = ""
    conclusions: list[str] = Field(default_factory=list)
    diagram: Optional[dict[str, Any]] = None
    art_prompt: str = ""

    @field_validator("layout")
    @classmethod
    def _known_layout(cls, v: str) -> str:
        v = (v or "").strip()
        return v if v in RENDERER_LAYOUTS else "bullets"


class DeckSpec(BaseModel):
    scenario: str
    qa_profile: str
    page_target: str = "medium"
    theme: str = "ivory"
    design_style: str = "editorial"
    title: str = ""
    subtitle: str = ""
    author: str = ""
    date: str = ""
    paper_title: str = ""
    reference: str = ""
    sections: list[str] = Field(default_factory=list)
    slides: list[DeckSlide] = Field(default_factory=list)

    @field_validator("theme")
    @classmethod
    def _known_theme(cls, v: str) -> str:
        return normalize_theme(v)


# 每种版式的字数软上限（超出在规格校验阶段截断并告警，防止渲染溢出）
LIMITS = {
    "bullets": (6, 60),        # (最多条数, 单条最长字数)
    "cols": (2, 110),
    "cards": (3, 90),
    "steps": (5, 50),
    "table_rows": 6,
    "conclusions": (4, 80),
    "quote": 120,
    "emphasis": 50,
    "caption": 60,
    "chart_categories": 8,
    "chart_series": 3,
}


def _normalize_chart(chart: Any) -> Optional[dict[str, Any]]:
    """图表规格规范化：type/categories/series；不合格返回 None。"""
    if not isinstance(chart, dict):
        return None
    ctype = str(chart.get("type") or "bar").lower()
    if ctype not in ("bar", "line", "area"):
        ctype = "bar"
    cats = [str(c).strip() for c in (chart.get("categories") or []) if str(c).strip()]
    if len(cats) < 2:
        return None
    if len(cats) > LIMITS["chart_categories"]:
        return None
    series_out: list[dict[str, Any]] = []
    for s in (chart.get("series") or [])[: LIMITS["chart_series"]]:
        if not isinstance(s, dict):
            continue
        vals_raw = s.get("values") or []
        if len(vals_raw) != len(cats):
            return None
        vals: list[float] = []
        for v in vals_raw[: len(cats)]:
            try:
                import math
                if isinstance(v, bool) or not math.isfinite(float(v)):
                    return None
                vals.append(float(v))
            except (TypeError, ValueError):
                return None
        if vals:
            series_out.append({"name": str(s.get("name") or "系列"), "values": vals})
    if not series_out:
        return None
    return {"type": ctype, "categories": cats, "series": series_out}


def validate_deck_spec(spec: DeckSpec) -> list[str]:
    """规格体检：返回告警列表（不阻断），并就地截断超限内容。"""
    warns: list[str] = []
    n = len(spec.slides)
    for i, s in enumerate(spec.slides, 1):
        if s.layout in FIGURE_LAYOUTS and not s.figure:
            warns.append(f"第{i}页 layout={s.layout} 但未指定图片，已降级为 bullets")
            s.layout = "bullets"
        if s.layout not in FIGURE_LAYOUTS | {"cover", "illustration"}:
            s.figure = ""
        if s.layout == "chart":
            norm = _normalize_chart(s.chart)
            if norm is None:
                warns.append(f"第{i}页图表数据不完整，已降级为 bullets")
                s.layout = "bullets"
                s.chart = None
            else:
                s.chart = norm
        else:
            s.chart = None
        max_n, max_len = LIMITS["bullets"]
        if len(s.bullets) > max_n:
            s.bullets = s.bullets[:max_n]
            warns.append(f"第{i}页要点超过{max_n}条，已截断")
        for b in s.bullets:
            if len(b) > max_len:
                warns.append(f"第{i}页有要点超过{max_len}字，请人工复核渲染效果")
        if len(s.cols) > LIMITS["cols"][0]:
            s.cols = s.cols[: LIMITS["cols"][0]]
        if len(s.cards) > LIMITS["cards"][0]:
            s.cards = s.cards[: LIMITS["cards"][0]]
        if len(s.steps) > LIMITS["steps"][0]:
            s.steps = s.steps[: LIMITS["steps"][0]]
        if s.table:
            rows = s.table.get("rows") or []
            if len(rows) > LIMITS["table_rows"]:
                s.table["rows"] = rows[: LIMITS["table_rows"]]
                warns.append(f"第{i}页表格超过{LIMITS['table_rows']}行，已截断")
        if len(s.conclusions) > LIMITS["conclusions"][0]:
            s.conclusions = s.conclusions[: LIMITS["conclusions"][0]]
    if n == 0:
        warns.append("规格为空：没有任何页面")
    return warns


# 大纲/内容 JSON 里需要拒绝出现在页面文本中的工作流词汇（与 pptqa 词表同源精简）
INTERNAL_TERMS_HINT = [
    "模板DNA", "模板 DNA", "template dna", "生产规划表", "视觉底稿", "原型库",
    "archetype", "variant id", "family id", "生产路径", "route b",
    "作为AI", "作为一个AI", "以下是为你生成", "我将为你", "TODO", "TBD",
    "lorem ipsum", "示例文本", "在此插入", "点击添加", "待补充", "XXX占位",
    "读图要点", "读图结论", "关键认识", "综合判断", "支持证据", "证据观察",
    "预期输出", "本文切口", "证据锚点", "本页重点", "一句话结论", "作者解释",
]


def scan_forbidden_text(spec: DeckSpec) -> list[str]:
    """内容生成后的软质检：发现禁用词返回告警（确定性 QA 由 pptqa 负责）。"""
    warns: list[str] = []
    joined_parts: list[str] = [spec.title, spec.subtitle]
    for i, s in enumerate(spec.slides, 1):
        joined_parts += [s.title, s.kicker, s.emphasis, s.caption, s.quote_text,
                         s.quote_source] + s.bullets + s.conclusions
        for c in s.cols + s.cards + s.steps:
            joined_parts += [c.get("head", ""), c.get("body", "")]
        if s.table:
            joined_parts += list(s.table.get("headers") or [])
            for row in s.table.get("rows") or []:
                joined_parts += [str(c) for c in row]
        if s.chart:
            for sr in s.chart.get("series") or []:
                joined_parts.append(str(sr.get("name") or ""))
            joined_parts += [str(c) for c in (s.chart.get("categories") or [])]
        if s.diagram:
            joined_parts += [str(n.get('label', '')) for n in s.diagram.get('nodes', [])]
    for part in joined_parts:
        low = (part or "").lower()
        for term in INTERNAL_TERMS_HINT:
            if term.lower() in low:
                warns.append(f"页面文本疑似包含内部/禁用词汇「{term}」：{part[:40]}")
                break
    return warns


def outline_from_llm(raw: object, scenario: str, page_target: str) -> Outline:
    """把 LLM 返回的大纲 dict 规范成 Outline（宽容解析）。"""
    data = raw if isinstance(raw, dict) else {}
    slides_raw = data.get("slides") or []
    slides: list[OutlineSlide] = []
    for item in slides_raw:
        if not isinstance(item, dict):
            continue
        try:
            slides.append(OutlineSlide(**{k: str(item.get(k, "") or "") for k in
                                          ("title", "layout", "section", "core", "need", "figure", "art_prompt")}))
        except ValidationError:
            continue
    return Outline(
        scenario=scenario if scenario in SCENARIOS else "literature",
        page_target=page_target if page_target in PAGE_TARGETS else "medium",
        theme=normalize_theme(str(data.get("theme") or "deep-blue")),
        title=str(data.get("title") or ""),
        subtitle=str(data.get("subtitle") or ""),
        paper_title=str(data.get("paper_title") or "")[:300],
        reference=str(data.get("reference") or "")[:250],
        sections=[str(x) for x in (data.get("sections") or []) if str(x).strip()][:8],
        slides=slides,
    ).normalized()


def strip_fence(text: str) -> str:
    """剥掉模型输出的 ``` 围栏。"""
    value = (text or "").strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if len(lines) >= 2:
            value = "\n".join(lines[1:]).strip()
            if value.endswith("```"):
                value = value[:-3].strip()
    return value


def extract_json(text: str) -> object:
    """从模型输出提取 JSON（对象或数组），兼容围栏与前后杂讯。

    两种模式都尝试、解析失败才换下一个 —— 不能靠正则顺序猜：
    数组响应会被 \\{.*\\} 截获，对象响应也会被 \\[.*\\] 截获。
    """
    value = strip_fence(text)
    import json
    for pattern in (r"\{.*\}", r"\[.*\]"):
        m = re.search(pattern, value, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                continue
    raise ValueError("模型输出缺少可解析的 JSON")

"""Importance Scorer：按真实内容为每条记忆计算重要度（0~1）。

个人记忆场景的语义：
- working / episodic：内容丰富度（实体密度 + 数字/时间 + 信息类别 + 信息量）
- semantic（档案条目）：档案类别基础分（荣誉/项目/个人信息高，其他低）+ 具体性加成
  + 有附件/有事件时间的小加成（资料越完整越可信）

双层打分：启发式默认；可选 LLM 评判（memory.importance_llm_judge=true）。
重要度参与检索排序与"待晋升/待完善"提示。
"""
from __future__ import annotations

import json
import logging
import math
import re
from typing import Optional, Tuple

from ..config import config

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 启发式信号常量
# ---------------------------------------------------------------------------

_ORG_SUFFIX = ("公司", "集团", "大学", "学院", "科技", "银行", "医院",
               "学校", "机构", "中心", "研究院", "工厂", "酒店", "机场", "政府",
               "部委", "协会", "实验室")

_FILLER = {"好", "好的", "嗯", "哦", "ok", "OK", "收到", "明白", "了解", "可以",
           "行", "对", "是的", "不用", "算了", "谢谢", "感谢", "辛苦了", "没问题",
           "知道了", "嗯嗯", "哈哈", "好吧"}

_IDENTITY_KW = ("我叫", "我的名字", "名字是", "我是", "我姓", "叫我", "公司",
                "上班", "任职", "职位", "邮箱", "电话", "微信", "毕业", "就读", "就读于")
_PREF_KW = ("喜欢", "偏好", "爱好", "爱吃", "习惯", "讨厌", "不喜欢",
            "想要", "希望", "倾向", "偏爱", "中意")
_HONOR_KW = ("奖", "荣誉", "获奖", "冠军", "一等奖", "二等奖", "三等奖", "特等奖",
             "金奖", "银奖", "铜奖", "优秀奖", "称号", "奖学金", "表彰", "优胜")

_LATIN_CAP = re.compile(r"\b[A-Z][A-Za-z0-9]{1,}\b")
_NUM = re.compile(r"\d")
_DATE = re.compile(r"(\d+\s*[年月日号点分])|(\d{1,2}[:：]\d{2})|(\d+\s*[万亿])")
_MONEY = re.compile(r"([¥￥$]\s*\d)|(\d+\s*[元块])")
_PUNCT = re.compile(r"[\s，。,.!！?？~～、…·\-—]+")

# 内容类（working / episodic）四因子权重，和为 1
_W_CONTENT = {"entity": 0.30, "number": 0.20, "category": 0.30, "length": 0.20}

# 档案类别基础分（个人记忆：荣誉与项目是查询价值最高的内容）
_CAT_BASE = {
    "honor": 0.92,
    "project": 0.88,
    "info": 0.90,
    "work": 0.82,
    "skill": 0.78,
    "preference": 0.80,
    "other": 0.60,
}


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


# ---------------------------------------------------------------------------
# 子信号
# ---------------------------------------------------------------------------

def _entity_score(text: str) -> Tuple[float, int]:
    ents = set()
    for suf in _ORG_SUFFIX:
        if suf in text:
            ents.add(suf)
    for m in _LATIN_CAP.findall(text):
        ents.add(m)
    n = len(ents)
    return _clamp(n / 3.0), n


def _number_score(text: str) -> Tuple[float, dict]:
    dates = len(_DATE.findall(text))
    money = len(_MONEY.findall(text))
    digits = len(_NUM.findall(text))
    raw = dates * 1.0 + money * 0.8 + min(digits, 8) * 0.1
    return _clamp(raw), {"dates": dates, "money": money, "digits": digits}


def _category_score(text: str, category: Optional[str]) -> Tuple[float, str]:
    if category == "info":
        return 0.95, "个人信息"
    if category == "honor":
        return 0.92, "荣誉奖项"
    if category == "project":
        return 0.88, "项目经历"
    if category == "work":
        return 0.82, "工作经历"
    if category == "skill":
        return 0.78, "技能证书"
    if category == "preference":
        return 0.80, "偏好习惯"
    if any(k in text for k in _HONOR_KW):
        return 0.88, "荣誉·推断"
    if any(k in text for k in _IDENTITY_KW):
        return 0.90, "身份·推断"
    if any(k in text for k in _PREF_KW):
        return 0.85, "偏好·推断"
    return 0.45, "general"


def _length_score(text: str) -> float:
    t = _PUNCT.sub("", text.strip())
    if not t or t in _FILLER or len(t) <= 2:
        return 0.10
    return _clamp(0.40 + (len(t) - 6) / 40.0, 0.40, 1.0)


# ---------------------------------------------------------------------------
# 两类打分函数（对外）
# ---------------------------------------------------------------------------

def score_content(text: str, category: Optional[str] = None) -> Tuple[float, dict]:
    """working / episodic：内容丰富度。"""
    text = text or ""
    e, e_n = _entity_score(text)
    num, num_d = _number_score(text)
    cat, cat_label = _category_score(text, category)
    ln = _length_score(text)
    score = (_W_CONTENT["entity"] * e + _W_CONTENT["number"] * num
             + _W_CONTENT["category"] * cat + _W_CONTENT["length"] * ln)
    bits = []
    if e_n:
        bits.append(f"{e_n}个实体")
    if num_d["dates"]:
        bits.append("含日期/时间")
    if num_d["money"]:
        bits.append("含金额")
    bits.append(cat_label)
    return _clamp(score), {
        "factors": {
            "实体密度": round(e, 2),
            "数字/时间": round(num, 2),
            "信息类别": round(cat, 2),
            "信息量": round(ln, 2),
        },
        "reason": "、".join(bits),
    }


def score_archive(category: Optional[str], value: str,
                  has_event_time: bool = False, n_attachments: int = 0) -> Tuple[float, dict]:
    """semantic 档案条目：类别基础分 + 具体性 / 完整度加成。"""
    cat = category if category in _CAT_BASE else "other"
    base = _CAT_BASE.get(cat, 0.60)
    v = value or ""
    concrete = 0.05 if (_NUM.search(v) or _LATIN_CAP.search(v)
                        or any(s in v for s in _ORG_SUFFIX)) else 0.0
    # 资料完整度：有发生时间 +0.04，有附件 +0.04（鼓励录全）
    completeness = (0.04 if has_event_time else 0.0) + (0.04 if n_attachments else 0.0)
    score = _clamp(base + concrete + completeness)
    bits = [f"{cat} 类档案"]
    if concrete:
        bits.append("含具体专名/数字")
    if has_event_time:
        bits.append("有发生时间")
    if n_attachments:
        bits.append(f"{n_attachments} 个附件")
    return score, {
        "factors": {
            "类别基础分": round(base, 2),
            "具体性加成": round(concrete, 2),
            "完整度加成": round(completeness, 2),
        },
        "reason": "，".join(bits),
    }


# ---------------------------------------------------------------------------
# 统一入口：就地给一条 MemoryItem 打分
# ---------------------------------------------------------------------------

def score_item(item) -> float:
    """启发式打分并写入 item.importance + item.metadata['importance_detail']。"""
    t = getattr(item, "memory_type", None)
    md = item.metadata if isinstance(item.metadata, dict) else {}

    if t in ("working", "episodic"):
        score, det = score_content(item.summary or item.text, md.get("category"))
    elif t == "semantic":
        score, det = score_archive(
            getattr(item, "category", None) or md.get("category"),
            item.text,
            has_event_time=bool(getattr(item, "event_time", None)),
            n_attachments=len(getattr(item, "attachments", []) or []),
        )
    else:
        score, det = 0.5, {"factors": {}, "reason": "unknown type"}

    item.importance = round(float(score), 3)
    det = dict(det)
    det.update({"method": "heuristic", "score": item.importance})
    md["importance_detail"] = det
    item.metadata = md
    return item.importance


# ---------------------------------------------------------------------------
# 可选：LLM 评判（config: memory.importance_llm_judge）
# ---------------------------------------------------------------------------

def llm_judge_enabled() -> bool:
    return bool(config.settings.get("memory", {}).get("importance_llm_judge", False))


async def score_with_llm(text: str) -> Optional[Tuple[float, str]]:
    """让 LLM 按 rubric 打分，失败返回 None（调用方回退启发式）。"""
    from ..llm.client import llm_client
    from ..llm.prompts import IMPORTANCE_JUDGE_PROMPT
    try:
        raw = await llm_client.chat(
            [{"role": "user", "content": IMPORTANCE_JUDGE_PROMPT.format(text=(text or "")[:600])}],
            temperature=0.0, max_tokens=120,
        )
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            return None
        obj = json.loads(m.group(0))
        return _clamp(float(obj.get("score", 0.5))), str(obj.get("reason", ""))[:120]
    except Exception as e:
        log.warning("LLM importance judge failed: %s", e)
        return None


async def score_item_maybe_llm(item) -> float:
    """先启发式；若开启 LLM 评判且为 semantic 档案条目，则用 LLM 覆盖。"""
    base = score_item(item)
    if (llm_judge_enabled() and getattr(item, "storage_tier", None) == "long"
            and getattr(item, "memory_type", None) == "semantic"):
        res = await score_with_llm(item.summary or item.text)
        if res:
            s, reason = res
            item.importance = round(s, 3)
            det = dict(item.metadata.get("importance_detail", {}))
            det.update({"method": "llm", "score": item.importance,
                        "reason": reason, "heuristic_baseline": base})
            item.metadata["importance_detail"] = det
    return item.importance

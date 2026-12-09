"""Retriever：跨三类检索 + 拼装 LLM prompt + 生成最终回答。

流程：recall（working 最近消息 / episodic 关键词 / semantic 向量或关键词）
      → build_messages → llm.chat → answer。
"""
from __future__ import annotations

import logging

from ..events.bus import bus
from ..llm.client import llm_client
from ..llm.prompts import ANSWER_PROMPT
from .episodic import episodic_memory
from .schema import MemoryItem
from .semantic import semantic_memory
from .working import working_memory
from .retrieval_index import context_excerpt


log = logging.getLogger(__name__)


# 类别提示词：问题里出现这些词 → 整类拉取该档案类别（列举类问题的广度召回）
CATEGORY_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("honor", ("荣誉", "获奖", "获得过", "拿过", "奖学金", "三好学生", "比赛", "竞赛",
               "奖项", "奖", "证书奖", "表彰", "优胜", "冠军", "金奖")),
    ("project", ("项目", "开发过", "做过什么", "做过哪些")),
    ("work", ("实习", "工作经历", "任职", "在职", "工作过")),
    ("skill", ("技能和证书", "技能与证书", "技能", "资格证", "等级证", "考过", "雅思", "托福", "四六级", "普通话")),
    ("preference", ("偏好", "喜欢什么", "习惯", "爱好")),
    ("info", ("教育背景", "教育经历", "教育", "学历", "学校", "专业", "毕业", "读研", "本科", "个人信", "籍贯", "联系方式")),
]

# 聚合类问题标志词：出现即加大召回广度
AGGREGATION_WORDS = ("哪些", "有什么", "所有", "全部", "列出", "列举", "盘点", "罗列",
                     "总结一下", "都有什么", "梳理", "汇总")


def _detect_hints(query: str) -> list[str]:
    q = query or ""
    from .categories import catalogue
    rows = catalogue()
    known = {r['id'] for r in rows}
    # A named custom category such as 科研项目 should not also enumerate every 项目经历.
    remaining = q.casefold()
    hinted = []
    for row in sorted(rows, key=lambda r: len(r['name']), reverse=True):
        label = row['name'].casefold()
        if label in remaining:
            hinted.append(row['id'])
            remaining = remaining.replace(label, ' ')
    hinted += [cat for cat, kws in CATEGORY_HINTS if cat in known and any(k in remaining for k in kws)]
    return list(dict.fromkeys(hinted))


def _is_aggregation(query: str) -> bool:
    q = query or ""
    return any(w in q for w in AGGREGATION_WORDS)


async def recall_semantic(memory, query: str, top_k: int = 12, *, complete_categories: bool = False,
                          category_query: str | None = None):
    """Shared retrieval for chat tools and legacy chat; no fixed category cutoff."""
    items = await memory.read(query, top_k=top_k)
    if complete_categories:
        seen = {it.id for it in items}
        for category in _detect_hints(category_query or query):
            scoped=getattr(memory,'read_category_for_query',None)
            candidates=await scoped(category,category_query or query) if scoped else await memory.read_by_category(category,limit=None)
            for item in candidates:
                if item.id not in seen:
                    seen.add(item.id)
                    items.append(item)
    return items


class Retriever:
    def __init__(self) -> None:
        self.working = working_memory
        self.episodic = episodic_memory
        self.semantic = semantic_memory

    async def recall(self, query: str, top_k: int = 4) -> dict[str, list[MemoryItem]]:
        """跨类检索。列举类/类别提示的问题自动加大广度并整类补全。"""
        result: dict[str, list[MemoryItem]] = {
            "working": [], "episodic": [], "semantic": [],
        }
        items = await self.working.read(query, top_k=8)
        result["working"] = items
        if items:
            await self._emit_class("working", items)

        # 广度策略：聚合问题或命中类别提示 → 加大 top_k 并整类拉取
        hinted = _detect_hints(query)
        broad = _is_aggregation(query) or bool(hinted)
        k = max(top_k, 14) if broad else top_k

        episodic_items = await self.episodic.read(query, top_k=top_k)
        result["episodic"] = episodic_items
        if episodic_items:
            await self._emit_class("episodic", episodic_items)

        semantic_items = await recall_semantic(self.semantic,query,top_k=k,
            complete_categories=_is_aggregation(query),category_query=query)
        result["semantic"] = semantic_items
        if semantic_items:
            await self._emit_class("semantic", semantic_items)

        counts = {k2: len(v) for k2, v in result.items()}
        await bus.publish({
            "type": "retrieve",
            "memory_type": None,
            "storage_tier": None,
            "summary": f"recall W={counts['working']} E={counts['episodic']} S={counts['semantic']}"
                       + (" [broad]" if broad else ""),
            "data": {"query": query[:60], **counts, "broad": broad, "hinted": hinted},
        })
        return result

    async def _emit_class(self, cls: str, items: list[MemoryItem]) -> None:
        await bus.publish({
            "type": "retrieve",
            "memory_type": cls,
            "storage_tier": items[0].storage_tier if items else None,
            "summary": f"{cls.upper()} → {len(items)} hit" + ("s" if len(items) > 1 else ""),
            "data": {"class": cls, "count": len(items)},
        })

    async def build_messages(self, query: str, recall: dict[str, list[MemoryItem]],
                             broad: bool = False, hinted: list[str] | None = None) -> list[dict]:
        def lines(items: list[MemoryItem], label: str) -> str:
            if not items:
                return "（无）"
            out = []
            budget = 60000 if label == 'S' else 8000
            used = 0
            shortened = False
            for it in items:
                # 档案条目带上类别 / 发生时间 / 附件文件名，方便 LLM 引用
                extra = ""
                if it.memory_type == "semantic":
                    bits = []
                    if it.category:
                        bits.append(it.category)
                    if it.event_time:
                        bits.append(f"时间:{it.event_time}")
                    if it.attachments:
                        bits.append("📎附件文件: " + "、".join(a.filename for a in it.attachments))
                    if bits:
                        extra = f" ({', '.join(bits)})"
                entry=f"- [{label}] {it.text}{extra}"
                if len(entry)>6000:
                    entry=f"- [{label}] "+context_excerpt(it.text,query,5800)+extra+'（该条文字已截断）'
                    shortened=True
                if used+len(entry)+1>budget:
                    break
                out.append(entry)
                used+=len(entry)+1
            if len(out)<len(items) or shortened:
                out.append(f'（上下文预算限制：候选共{len(items)}条，本次仅提供{len(out)}条，部分文字可能截断；不可声称已完整列举，请缩小范围。）')
            return "\n".join(out)

        semantic_block = lines(recall.get("semantic", []), "S")
        if broad and hinted:
            cats = "、".join(hinted)
            semantic_block += (
                f"\n\n（本次是列举类提问，命中类别：{cats}。请依据上面检索到的档案条目，"
                f"按问题范围列出已提供条目；若有预算或截断提示，须说明尚不完整，不能声称全部；"
                f"若某类一条都没有，才可以说记忆里没有记录。）"
            )

        system = ANSWER_PROMPT.format(
            working=lines(recall.get("working", []), "W"),
            episodic=lines(recall.get("episodic", []), "E"),
            semantic=semantic_block,
            question=query,
        )
        return [{"role": "system", "content": system}, {"role": "user", "content": query}]

    async def answer(self, query: str) -> dict:
        """检索 → 拼 prompt → 调 LLM → 返回。"""
        recall = await self.recall(query, top_k=4)
        broad = _is_aggregation(query)
        hinted = _detect_hints(query)

        messages = await self.build_messages(query, recall, broad=broad, hinted=hinted)
        prompt_chars = sum(len(m["content"]) for m in messages)
        await bus.publish({
            "type": "retrieve",
            "memory_type": None,
            "storage_tier": None,
            "summary": f"prompt built ({prompt_chars} chars, {len(messages)} msgs)",
            "data": {"stage": "build", "chars": prompt_chars, "n_msgs": len(messages)},
        })

        await bus.publish({
            "type": "llm.generate",
            "memory_type": None, "storage_tier": None,
            "summary": "calling LLM…",
            "data": {"stage": "start"},
        })

        try:
            ans = await llm_client.chat(messages, temperature=0.4, max_tokens=1024)
        except Exception as e:
            log.error("LLM call failed: %s", e)
            await bus.publish({
                "type": "error",
                "memory_type": None,
                "storage_tier": None,
                "summary": f"LLM call failed: {e}",
                "data": {"stage": "error"},
            })
            buf = []
            for label, items in recall.items():
                for it in items:
                    buf.append(f"[{label}] {it.text}")
            fallback = "\n".join(buf) if buf else "[LLM 调用失败，且无可用记忆]"
            return {"answer": fallback, "recall": recall, "error": str(e)}

        await bus.publish({
            "type": "llm.generate",
            "memory_type": None, "storage_tier": None,
            "summary": f"LLM ← {ans[:60]!r} (len={len(ans)})",
            "data": {"stage": "end", "answer_len": len(ans)},
        })
        return {"answer": ans, "recall": recall}


# 单例
retriever = Retriever()

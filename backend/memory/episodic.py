"""Episodic Memory：历史对话摘要（mid 档）。

每条是一段对话的 LLM 摘要，供后续问答时引用（"之前我们聊过…"）。
"""
from __future__ import annotations

import logging

from ..events.bus import bus
from ..persistence.jsonl_store import JsonlStore
from .base import MemoryBase
from .importance import score_item
from .schema import MemoryItem
from .retrieval_index import index_for, invalidate


log = logging.getLogger(__name__)


class EpisodicMemory(MemoryBase):
    """情景记忆。默认 tier=mid。"""

    memory_type = "episodic"
    default_tier = "mid"

    def __init__(self) -> None:
        self._items: list[MemoryItem] = []
        self._load()

    def _load(self) -> None:
        self._items = JsonlStore.read("episodic", "mid")
        changed = False
        for it in self._items:
            if "importance_detail" not in (it.metadata or {}):
                score_item(it)
                changed = True
        if changed:
            self._persist()
        log.info("episodic loaded: %d items", len(self._items))

    def _persist(self) -> None:
        invalidate(self)
        try:
            JsonlStore.write_all("episodic", "mid", self._items)
        except BaseException:
            self._items = JsonlStore.read("episodic", "mid")
            invalidate(self)
            raise

    async def write(self, item: MemoryItem) -> MemoryItem:
        item.memory_type = "episodic"
        item.storage_tier = "mid"
        score_item(item)
        self._items.append(item)
        self._persist()
        await bus.publish({
            "type": "write",
            "memory_type": "episodic",
            "storage_tier": "mid",
            "summary": f"+1 episodic · total={len(self._items)}",
            "data": {"id": item.id, "summary_preview": (item.summary or item.text)[:60]},
        })
        return item

    async def read(self, query: str, top_k: int = 5) -> list[MemoryItem]:
        """Reuse an account-local inverted index; writes invalidate it."""
        if not self._items or top_k <= 0 or not (query or '').strip():
            return []
        out=index_for(self).rank(query,limit=top_k)
        for it in out:
            it.touch()
        return out

    async def list_all(self) -> list[MemoryItem]:
        return list(self._items)

    async def delete(self, item_id: str) -> bool:
        before = len(self._items)
        self._items = [x for x in self._items if x.id != item_id]
        if len(self._items) < before:
            self._persist()
            return True
        return False

    async def clear(self) -> None:
        self._items.clear()
        self._persist()
        await bus.publish({
            "type": "write",
            "memory_type": "episodic",
            "storage_tier": "mid",
            "summary": "episodic cleared",
            "data": {},
        })


# 单例
from ..runtime_paths import ScopedProxy
episodic_memory = ScopedProxy(EpisodicMemory)

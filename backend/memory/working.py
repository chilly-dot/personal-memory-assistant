"""Working Memory：当前会话最近消息，FIFO 队列（默认档位 short）。"""
from __future__ import annotations

import logging

from ..config import config
from ..events.bus import bus
from .base import MemoryBase
from .importance import score_item
from .schema import MemoryItem


log = logging.getLogger(__name__)


class WorkingMemory(MemoryBase):
    """对话级 FIFO。容量溢出时由 Summarizer 接管。"""

    memory_type = "working"
    default_tier = "short"

    def __init__(self) -> None:
        from ..persistence.jsonl_store import JsonlStore
        self._items: list[MemoryItem] = JsonlStore.read('working', 'short')

    def _save(self):
        from ..persistence.jsonl_store import JsonlStore
        try:
            JsonlStore.write_all('working', 'short', self._items)
        except BaseException:
            self._items = JsonlStore.read('working', 'short')
            raise

    @property
    def capacity(self) -> int:
        return int(config.settings.get("memory", {}).get("short_capacity", 20))

    async def write(self, item: MemoryItem) -> MemoryItem:
        item.memory_type = "working"
        item.storage_tier = "short"
        score_item(item)
        self._items.append(item)
        self._save()
        await bus.publish({
            "type": "write",
            "memory_type": "working",
            "storage_tier": "short",
            "summary": f"+1 working · total={len(self._items)}",
            "data": {"id": item.id, "count": len(self._items), "text_preview": item.text[:60]},
        })
        return item

    async def read(self, query: str = "", top_k: int = 5) -> list[MemoryItem]:
        """返回最近 N 条（对话上下文按时间即可，不参与相似度检索）。"""
        return list(self._items[-top_k:])

    async def list_all(self) -> list[MemoryItem]:
        return list(self._items)

    async def delete(self, item_id: str) -> bool:
        before = len(self._items)
        self._items = [x for x in self._items if x.id != item_id]
        self._save()
        return len(self._items) < before

    async def clear(self) -> None:
        self._items.clear()
        self._save()
        await bus.publish({
            "type": "write",
            "memory_type": "working",
            "storage_tier": "short",
            "summary": "working cleared",
            "data": {},
        })

    def needs_summarize(self) -> bool:
        return len(self._items) > self.capacity

    def overflow_count(self) -> int:
        return max(0, len(self._items) - self.capacity)

    async def evict(self, n: int) -> list[MemoryItem]:
        """evict 最早的 n 条（供 Summarizer 调用）。"""
        if n <= 0 or not self._items:
            return []
        n = min(n, len(self._items))
        evicted = self._items[:n]
        del self._items[:n]
        self._save()
        await bus.publish({
            "type": "write",
            "memory_type": "working",
            "storage_tier": "short",
            "summary": f"evicted {n} → episodic",
            "data": {"evicted_count": n},
        })
        return evicted


# 单例
from ..runtime_paths import ScopedProxy
working_memory = ScopedProxy(WorkingMemory)

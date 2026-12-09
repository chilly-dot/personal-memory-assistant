"""事件总线：内存 fan-out，推送 SSE。

详见 CLAUDE.md §7。
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any


log = logging.getLogger(__name__)


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


class EventBus:
    """单例事件总线。每个订阅者持有一个独立 asyncio.Queue。"""

    def __init__(self) -> None:
        self._subscribers: list[asyncio.Queue] = []
        self._lock = asyncio.Lock()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1024)
        self._subscribers.append(q)
        log.info("SSE subscriber added, total=%d", len(self._subscribers))
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._subscribers:
            self._subscribers.remove(q)
            log.info("SSE subscriber removed, total=%d", len(self._subscribers))

    async def publish(self, event: dict[str, Any]) -> None:
        if "ts" not in event:
            event["ts"] = _now_ms()
        # 慢消费者保护：满了就丢这一条
        dropped = 0
        for q in self._subscribers:
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                dropped += 1
        if dropped:
            log.warning("event dropped for %d slow subscribers", dropped)


# 单例
from ..runtime_paths import ScopedProxy
bus = ScopedProxy(EventBus)

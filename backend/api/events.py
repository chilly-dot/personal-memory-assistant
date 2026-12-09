"""/api/events SSE 长连接端点。

详见 CLAUDE.md §6 / §7。
"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from ..events.bus import bus


log = logging.getLogger(__name__)
router = APIRouter()


@router.get("/events")
async def events(request: Request):
    """SSE 长连接：前端 new EventSource('/api/events') 订阅。"""
    from .. import server_mode, accounts
    token = request.cookies.get(accounts.COOKIE)

    async def event_generator():
        queue = bus.subscribe()
        # 连接建立立刻发 hello（时间戳交给 bus 自动填）
        hello = {
            "type": "system.info",
            "memory_type": None,
            "storage_tier": None,
            "summary": "SSE connected",
            "data": {},
        }
        try:
            await bus.publish(hello)
            first = await queue.get()
            yield f"data: {json.dumps(first, ensure_ascii=False)}\n\n"
            while True:
                # 等下一条事件
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    event = None
                if server_mode.enabled() and not accounts.authenticated(token):
                    break
                if event is None:
                    yield ': heartbeat\n\n'
                    continue
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                if event.get("type") == "account.revoked":
                    break
        except asyncio.CancelledError:
            log.info("SSE client disconnected")
            raise
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # 关掉 nginx 缓冲
            "Connection": "keep-alive",
        },
    )

"""AI 热点路由：把 AIHOT Agent API 包成应用内 JSON 接口。

GET /api/aihot/latest?window=24h|7d   过去 24 小时 / 最近 7 天
GET /api/aihot/hot                    现在最热的多源事件
GET /api/aihot/daily                  AIHOT 日报
GET /api/aihot/search?q=关键词        公司/产品/模型/人物/话题（最近 7 天）
"""
from __future__ import annotations

from fastapi import APIRouter, Query

from .. import aihot

router = APIRouter(prefix="/aihot")


@router.get("/latest")
async def aihot_latest(window: str = Query("24h", pattern="^(24h|7d)$"), force: bool = False):
    data = await aihot.fetch("latest" if window == "24h" else "latest?window=7d", force=force)
    return data


@router.get("/hot")
async def aihot_hot(force: bool = False):
    return await aihot.fetch("hot", force=force)


@router.get("/daily")
async def aihot_daily(force: bool = False):
    return await aihot.fetch("daily", force=force)


@router.get("/search")
async def aihot_search(q: str = Query(..., min_length=2, max_length=80)):
    from urllib.parse import quote
    return await aihot.fetch(f"search?q={quote(q)}")

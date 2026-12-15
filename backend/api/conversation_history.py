"""Explicit history lookup and optional bounded embedding batches."""
from contextlib import contextmanager
from uuid import uuid4
import asyncio
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field
from .. import conversation_history as history, ai_governance

router=APIRouter(prefix='/conversation-history')

@contextmanager
def budget():
    holder={'id':'history-'+uuid4().hex}
    with ai_governance.task_scope(holder):
        limits=holder['ai_budget']['limits']
        if limits['currency']!='CNY':raise HTTPException(409,'请先将预算币种设为CNY并核对模型价格')
        limits['max_cost']=min(limits['max_cost'] or 8,8)
        yield

@router.get('/status')
async def status():return await asyncio.to_thread(history.status)

@router.post('/search')
async def search(value:history.HistoryQuery):
    with budget():return await history.search(value)

@router.post('/read')
async def read(value:history.HistoryRead):
    try:return await asyncio.to_thread(history.read,value)
    except KeyError:raise HTTPException(404,'原对话不存在或不属于当前账号') from None

class Batch(BaseModel):
    limit:int=Field(default=10,ge=1,le=30)

@router.post('/backfill')
async def backfill():
    count=await asyncio.to_thread(history.backfill)
    return {'indexed_tasks':count,'status':await asyncio.to_thread(history.status)}

@router.post('/reindex')
async def reindex(value:Batch):
    with budget():return await history.reindex(value.limit)

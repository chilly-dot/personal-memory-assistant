"""待办事项独立 API。"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from .attachments import canonicalize_attachments
from ..memory import semantic_memory
from ..memory.schema import MAX_ATTACHMENTS
from ..todo_memory import cleanup_unreferenced_files, sync_todo_memory
from ..todos import TodoInput, TodoPatch, TodoConflict, is_overdue, todo_store
from ..daily_reminders import daily_reminders, ReminderConflict
from ..todo_alarms import todo_alarms
from ..todo_intelligence import urgency,enrich
from ..todos import local_now
from pydantic import BaseModel, Field


from .memory_todos import router as memory_links_router

router = APIRouter()
router.include_router(memory_links_router)
log = logging.getLogger(__name__)


@router.get("/todos")
def list_todos(status: str = Query("pending", pattern="^(pending|completed|all)$"), q: str = ""):
    items = todo_store.list(status, q)
    return [{**it.model_dump(), "overdue": is_overdue(it),'urgency':urgency(it,local_now())} for it in items]


@router.get("/todos/stats")
def todo_stats():
    items = todo_store.list("all")
    return {
        "pending": sum(it.status == "pending" for it in items),
        "completed": sum(it.status == "completed" for it in items),
        "overdue": sum(is_overdue(it) for it in items),
    }


class ManualTodoInput(TodoInput):
    request_id: str | None = Field(default=None,pattern=r'^[a-f0-9]{32}$')


@router.get('/todos/save-capabilities')
def save_capabilities():
    return {'manual_create_receipts':1,'todo_edit_revision':1,'recycle_bin':1}


@router.get('/todos/item/{item_id}')
def read_todo(item_id:str):
    item=todo_store.get(item_id)
    if item is None:raise HTTPException(404,'待办不存在')
    return item.model_dump(mode='json')


@router.post("/todos", status_code=201)
def create_todo(data: ManualTodoInput):
    try:
        from ..todo_requests import create_once
        value=TodoInput.model_validate(data.model_dump(exclude={'request_id'},exclude_unset=True))
        return create_once(todo_store,value,getattr(data,'request_id',None),canonicalize_attachments)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.patch("/todos/{item_id}")
async def update_todo(item_id: str, patch: TodoPatch):
    return await apply_todo_update(item_id,patch,origin='manual')


async def apply_todo_update(item_id,patch,*,origin):
    before = todo_store.get(item_id)
    if before is None:
        raise HTTPException(404, "待办不存在")
    try:
        if "attachments" in patch.model_fields_set:
            patch.attachments = canonicalize_attachments(patch.attachments or [],limit=max(MAX_ATTACHMENTS,len(before.attachments)))
        item = todo_store.update(item_id, patch,origin=origin)
    except TodoConflict as exc:
        raise HTTPException(409,{'message':str(exc),'current':exc.current}) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not item:
        raise HTTPException(404, "待办不存在")
    try:
        await sync_todo_memory(item)
        removed = [a for a in before.attachments if a.file_id not in {x.file_id for x in item.attachments}]
        await cleanup_unreferenced_files(removed)
    except Exception as exc:
        log.warning("todo memory sync skipped for %s: %s", item.id, exc)
    return item.model_dump()


@router.post("/todos/{item_id}/complete")
def complete_todo(item_id: str, expected_revision: int | None = None):
    try:
        result = todo_store.complete(item_id, expected_revision=expected_revision)
    except TodoConflict as exc:
        raise HTTPException(409, '待办已变更，请核对后再完成') from exc
    if not result:
        raise HTTPException(404, "待办不存在")
    completed, following = result
    return {
        "completed": completed.model_dump(),
        "next": following.model_dump() if following else None,
    }


@router.delete("/todos/{item_id}")
async def delete_todo(item_id: str):
    from ..recycle_bin import move_todo
    return await move_todo(item_id,store=todo_store,memory=semantic_memory)


@router.get("/todos/reminders")
async def todo_reminders():
    """完整每日提醒；读取不代表用户已经查看。"""
    data=daily_reminders.snapshot()
    _sync_desktop()
    return data


class AlarmPoll(BaseModel):
    audible: bool = False


class AlarmAcknowledgement(BaseModel):
    event_ids: list[Annotated[str,Field(min_length=64,max_length=64,pattern=r'^[a-f0-9]{64}$')]] = Field(min_length=1,max_length=100)


@router.post('/todos/alarms/poll')
def poll_alarms(req:AlarmPoll):
    return todo_alarms.poll(audible=req.audible)


@router.post('/todos/alarms/acknowledge')
def acknowledge_alarms(req:AlarmAcknowledgement):
    try:data=todo_alarms.acknowledge(req.event_ids)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc
    from .. import desktop
    if desktop.controller:desktop.controller.refresh_alarm_reminders()
    return data


@router.post('/todos/alarms/snooze')
def snooze_alarms(req:AlarmAcknowledgement):
    try:return todo_alarms.snooze(req.event_ids)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc


@router.post('/todos/intelligence/rebuild')
def rebuild_todo_intelligence():
    with todo_store.lock,todo_store.database.transaction():
        items=todo_store._read();changed=0;locked=0
        for item in items:
            if item.status!='pending':continue
            if item.priority_mode=='manual':locked+=1;continue
            enrich(item);changed+=1
        todo_store._write(items)
    return {'processed':changed,'manual_preserved':locked,'paid_calls':0,'note':'本地保底整理；手动优先级保留，语义细化可在对话中要求AI分析'}


@router.get('/todos/intelligence/preferences')
def todo_preferences():
    return {'examples':todo_alarms.preferences()}


@router.delete('/todos/intelligence/preferences')
def clear_todo_preferences():
    todo_alarms.forget_preferences()
    return {'cleared':True}


def _sync_desktop():
    from .. import desktop
    if desktop.controller:
        desktop.controller.refresh_daily_reminders()


class ReminderAcknowledgement(BaseModel):
    day: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    review_id: str = Field(pattern=r'^[0-9a-f]{64}$')


@router.post('/todos/reminders/acknowledge')
def acknowledge_reminders(req:ReminderAcknowledgement):
    try:
        data=daily_reminders.acknowledge(req.day,req.review_id)
    except ReminderConflict as exc:
        raise HTTPException(409,str(exc)) from exc
    _sync_desktop()
    return data

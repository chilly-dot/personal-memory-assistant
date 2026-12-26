"""A daily ordered selection of existing tasks. Never duplicates tasks or deadlines."""
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..mobile_workspace import _put
from ..persistence.core_store import CoreStore
from ..todos import local_now, todo_store
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/priorities')
BOOK = 'daily_priorities'


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Selection(Model):
    id: str
    ids: list[str] = Field(max_length=3)
    revision: int = Field(ge=0)

    @field_validator('id')
    @classmethod
    def day(cls,v):
        if date.fromisoformat(v).isoformat()!=v:
            raise ValueError('无效日期')
        return v

    @field_validator('ids')
    @classmethod
    def unique(cls,v):
        if len(set(v))!=len(v) or any(not k or len(k)>100 for k in v):
            raise ValueError('任务重复或无效')
        return v


class Saved(Selection):
    revision: int = Field(ge=1)


class Finish(Model):
    day: str
    revision: int = Field(ge=1)
    task_revision: int = Field(ge=1)
    confirmed: Literal[True]


BACKUP = {BOOK:Saved}


def plan(db,day):
    rows = db.read_ids(BOOK,[day])
    return rows[0] if rows else dict(id=day,revision=0,ids=[])


def daily(day):
    db = CoreStore()
    with db.transaction():
        row = plan(db,day)
        tasks = {r['id']:r for r in db.read_ids('todos',row['ids'])}
    chosen = []
    for k in row['ids']:
        t = tasks.get(k)
        chosen.append(dict(id=k,title=t['title'],status=t['status'],due_at=t.get('due_at'),
                           revision=t.get('revision',1)) if t else dict(id=k,title='原待办已删除',status='missing'))
    counts = dict(selected=len(chosen),completed=sum(r['status']=='completed' for r in chosen),
                  pending=sum(r['status']=='pending' for r in chosen))
    return dict(day=day,revision=row['revision'],chosen=chosen,totals=counts)


@router.get('')
def listing(q: str=Query('',max_length=120), offset: int=Query(0,ge=0)):
    today = local_now().date()
    with CoreStore().transaction() as conn:
        result = daily(str(today))
        previous = daily(str(today-timedelta(days=1)))
        selected = {t['id'] for t in result['chosen']}
        carry = {t['id'] for t in previous['chosen'] if t['status']=='pending'}
        # Project only the fields used by the picker. Do not load task notes or attachments.
        rows = conn.execute("""SELECT id,json_extract(body,'$.title'),json_extract(body,'$.due_at'),
            json_extract(body,'$.priority') FROM records WHERE collection='todos' AND status='pending'
            ORDER BY position DESC""")
        needle = q.casefold()
        candidates = [r for r in rows if r[0] not in selected and needle in r[1].casefold()]
    levels = {'critical':0,'high':1,'normal':2,'low':3}
    candidates.sort(key=lambda r:(r[0] not in carry,levels.get(r[3],2),r[2] or '9999'))
    items = [dict(id=k,title=title,due_at=due,yesterday=k in carry)
             for k,title,due,_ in candidates[offset:offset+20]]
    return dict(**result,items=items,total=len(candidates))


def check(db,day,revision):
    current = plan(db,day)
    if day!=str(local_now().date()) or current['revision']!=revision:
        raise HTTPException(409,'日期或计划已变化，请刷新后重新操作')
    return current


@router.post('')
def save(req: Selection):
    db = CoreStore()
    with db.transaction():
        current = check(db,req.id,req.revision)
        added = set(req.ids)-set(current['ids'])
        if {r['id'] for r in db.read_ids('todos',added) if r['status']=='pending'}!=added:
            raise HTTPException(409,'只能添加当前账号中未完成的待办')
        _put(db,BOOK,dict(id=req.id,ids=req.ids,revision=req.revision+1))
    return {'ok':True}


@router.post('/{identity}/complete')
def finish(identity: str, req: Finish):
    db = CoreStore()
    with todo_store.lock,db.transaction():
        current = check(db,req.day,req.revision)
        task = todo_store.get(identity)
        if (identity not in current['ids'] or not task or task.status!='pending'
                or task.revision!=req.task_revision):
            raise HTTPException(409,'任务已变化，请刷新后核对')
        todo_store.complete(identity)
        return {'ok':True}


def register(registry):
    async def read(task,args):
        return daily(str(local_now().date()))['totals']
    registry.register(ToolSpec('priorities_counts','只统计今日重点的已选、完成和待办数量',Model,'read',read))

"""Reusable checklists. A preview never creates tasks."""
from datetime import date,timedelta
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..mobile_workspace import _put
from ..persistence.core_store import CoreStore
from ..todos import TodoInput, todo_store
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/playbooks')
BOOK = 'checklist_templates'


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Step(Model):
    title: str = Field(min_length=1,max_length=180)
    offset: int = Field(ge=0,le=365,strict=True)


class Edit(Model):
    id: str = Field(pattern=r'^[a-f0-9]{32}$')
    title: str = Field(min_length=1,max_length=100)
    steps: list[Step] = Field(min_length=1,max_length=12)
    revision: int = Field(ge=0)

    @model_validator(mode='after')
    def distinct(self):
        if len({re.sub(r'\s+','',s.title) for s in self.steps})!=len(self.steps):
            raise ValueError('请合并重复任务')
        return self


class Saved(Edit):
    revision: int = Field(ge=1)
    archived: bool


class Archive(Model):
    revision: int = Field(ge=1)
    archived: bool


class Run(Model):
    revision: int = Field(ge=1)
    day: date


class Apply(Run):
    confirmed: Literal[True]


BACKUP = {BOOK:Saved}


def stats(rows):
    active = [r for r in rows if not r['archived']]
    return dict(active=len(active),steps=sum(len(r['steps']) for r in active),archived=len(rows)-len(active))


@router.get('')
def listing(q: str=Query('',max_length=120),archived: bool=False,offset: int=Query(0,ge=0)):
    rows = CoreStore().read(BOOK)
    found = [r for r in reversed(rows) if r['archived']==archived and q.casefold() in
             ' '.join([r['title'],*(s['title'] for s in r['steps'])]).casefold()]
    return dict(items=found[offset:offset+20],total=len(found),totals=stats(rows))


def checked(db,identity,revision,include_archived=False):
    rows = db.read_ids(BOOK,[identity])
    if not rows:
        raise HTTPException(404,'模板不存在')
    row = rows[0]
    if row['revision']!=revision or (row['archived'] and not include_archived):
        raise HTTPException(409,'模板已变化，请刷新并重新预览')
    return row


@router.post('')
def save(req: Edit):
    db = CoreStore()
    with db.transaction():
        if req.revision:
            checked(db,req.id,req.revision)
        elif db.read_ids(BOOK,[req.id]):
            raise HTTPException(409,'模板已保存，请刷新')
        row = dict(**req.model_dump(exclude={'revision'}),archived=False,revision=req.revision+1)
        _put(db,BOOK,row)
        return row


@router.post('/{identity}/archive')
def archive(identity: str,req: Archive):
    db = CoreStore()
    with db.transaction():
        row = checked(db,identity,req.revision,True)
        row.update(archived=req.archived,revision=req.revision+1)
        _put(db,BOOK,row)
        return {'ok':True}


def plan(db,identity,req):
    row = checked(db,identity,req.revision)
    if not 1900<=req.day.year<=2099 or req.day+timedelta(days=max(s['offset'] for s in row['steps']))>date(2099,12,31):
        raise HTTPException(422,'生成的截止日期需要在 1900 至 2099 年之间')
    source = f'playbooks:{identity}:{req.day}'
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM records WHERE collection='todos' AND source_id GLOB ? LIMIT 1",
                        (source+':*',)).fetchone():
            raise HTTPException(409,'这个模板在该起始日已生成待办，请在待办清单查看')
    return source,[dict(title=s['title'],due_at=str(req.day+timedelta(days=s['offset']))) for s in row['steps']]


@router.post('/{identity}/preview')
def preview(identity: str,req: Run):
    db = CoreStore()
    with db.transaction():
        return {'items':plan(db,identity,req)[1]}


@router.post('/{identity}/apply')
def apply(identity: str,req: Apply):
    db = CoreStore()
    with todo_store.lock,db.transaction():
        source,items = plan(db,identity,req)
        tasks = todo_store.create_many([TodoInput(**item) for item in items],source_id=source)
        return {'created':len(tasks)}


def register(registry):
    async def read(task,args):
        return stats(CoreStore().read(BOOK))
    registry.register(ToolSpec('playbooks_counts','仅统计清单模板和步骤数量，不返回内容',Model,'read',read))

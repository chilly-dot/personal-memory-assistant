"""Private reflections, one per local calendar date. Sharing a task is a separate write."""
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..mobile_workspace import _put
from ..persistence.core_store import CoreStore
from ..todos import TodoInput, local_now, todo_store
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/journal')
BOOK = 'daily_reflections'


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Entry(Model):
    id: str
    title: str = Field(min_length=1,max_length=100)
    wins: str = Field(min_length=1,max_length=3000)
    challenge: str = Field(default='',max_length=2000)
    next_step: str = Field(default='',max_length=180)

    @field_validator('id')
    @classmethod
    def day(cls,v):
        day = date.fromisoformat(v)
        if day.isoformat()!=v or not 1900<=day.year<=2099:
            raise ValueError('日期无效')
        return v


class Edit(Entry):
    revision: int = Field(ge=0)


class Saved(Entry):
    revision: int = Field(ge=1)
    archived: bool
    todo_id: str | None = Field(default=None,pattern=r'^[a-f0-9]{32}$')


class Revision(Model):
    revision: int = Field(ge=1)


class Archive(Revision):
    archived: bool


class Share(Revision):
    confirmed: Literal[True]
    due_on: date


BACKUP = {BOOK:Saved}


def public_titles(db):
    # The consumer never receives reflection text, even when searching.
    with db.transaction() as conn:
        return conn.execute("""SELECT id,json_extract(body,'$.title') FROM records
            WHERE collection=? AND json_extract(body,'$.archived')=0""",(BOOK,)).fetchall()


def counts(days):
    today = local_now().date()
    last = today if str(today) in days else today-timedelta(days=1)
    streak = 0
    while str(last-timedelta(days=streak)) in days:
        streak += 1
    return dict(days=len(days),month=sum(d.startswith(today.strftime('%Y-%m')) for d in days),streak=streak)


@router.get('')
def listing(q: str=Query('',max_length=120), archived: bool=False, offset: int=Query(0,ge=0)):
    db = CoreStore()
    with db.transaction():
        rows = db.read(BOOK)
        days = {r['id'] for r in rows if not r['archived']}
        matches = sorted([r for r in rows if r['archived']==archived and q.casefold() in
                          ' '.join(r[k] for k in ('id','title','wins','challenge','next_step')).casefold()],
                         key=lambda r:r['id'],reverse=True)
        items = matches[offset:offset+20]
        tasks = {t['id']:t for t in db.read_ids('todos',[r['todo_id'] for r in items if r.get('todo_id')])}
        for r in items:
            todo = tasks.get(r.get('todo_id'))
            r['state'] = (todo['status'] if todo and todo.get('source_id')=='journal:'+r['id']
                          else 'missing' if r.get('todo_id') else '')
    return dict(items=items,total=len(matches),totals=counts(days),today=str(local_now().date()))


def get(db,day,revision):
    rows = db.read_ids(BOOK,[day])
    if not rows:
        raise HTTPException(404,'复盘不存在')
    if rows[0]['revision']!=revision:
        raise HTTPException(409,'记录已更新，请刷新后重新核对')
    return rows[0]


@router.post('')
def save(req: Edit):
    if req.id>str(local_now().date()):
        raise HTTPException(422,'请选今天或之前的日期')
    db = CoreStore()
    with db.transaction():
        old = db.read_ids(BOOK,[req.id])
        prev = old[0] if old else {}
        if prev.get('archived') or prev.get('revision',0)!=req.revision:
            raise HTTPException(409,'该日期已记录或内容有变化，请在列表中编辑或恢复原记录')
        if prev.get('todo_id') and req.next_step!=prev['next_step']:
            raise HTTPException(409,'下一步已转为待办，请在待办清单中修改')
        row = Saved(**req.model_dump(exclude={'revision'}),revision=req.revision+1,
                    archived=False,todo_id=prev.get('todo_id')).model_dump()
        _put(db,BOOK,row)
        return row


@router.post('/{day}/archive')
def archive(day: str, req: Archive):
    db = CoreStore()
    with db.transaction():
        row = get(db,day,req.revision)
        row.update(archived=req.archived,revision=req.revision+1)
        _put(db,BOOK,row)
        return {'ok':True}


@router.post('/{day}/todo')
def share(day: str, req: Share):
    db = CoreStore()
    with todo_store.lock, db.transaction():
        row = get(db,day,req.revision)
        if row['archived'] or row.get('todo_id') or not row['next_step']:
            raise HTTPException(409,'没有可转为待办的新计划')
        if str(req.due_on)<day:
            raise HTTPException(422,'截止日不能早于复盘日期')
        task = todo_store.create(TodoInput(title=row['next_step'],due_at=str(req.due_on)),source_id='journal:'+day)
        if task.title!=row['next_step'] or task.due_at!=str(req.due_on):
            raise HTTPException(409,'存在同日的历史待办，请先在待办清单核对')
        row.update(todo_id=task.id,revision=req.revision+1)
        _put(db,BOOK,row)
        return dict(id=task.id)


def register(registry):
    async def read(task,args):
        return counts({k for k,_ in public_titles(CoreStore())})
    registry.register(ToolSpec('journal_counts','只统计复盘总天数、本月和连续天数，不返回标题或正文',Model,'read',read))

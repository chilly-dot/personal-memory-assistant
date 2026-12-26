"""One account-wide clock. Only completed sessions enter encrypted backups."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..mobile_workspace import _put
from ..persistence.core_store import CoreStore
from ..todos import LOCAL_TZ, local_now
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/focus')
BOOK = 'focus_sessions'
CLOCK = 'focus_clock'
ID = r'^[a-f0-9]{32}$'


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Start(Model):
    id: str = Field(pattern=ID)
    title: str = Field(default='',max_length=180)
    minutes: int = Field(ge=1,le=120,strict=True)
    todo_id: str | None = Field(default=None,min_length=1,max_length=100)


class Completed(Start):
    title: str = Field(min_length=1,max_length=180)
    end_ms: int = Field(ge=0,le=4102444800000)


class Control(Model):
    id: str = Field(pattern=ID)
    revision: int = Field(ge=1)
    action: Literal['pause','resume','cancel']


BACKUP = {BOOK:Completed}


def timestamp():
    return int(local_now().timestamp()*1000)


def clock(db,now):
    rows = db.read_ids(CLOCK,['active'])
    if not rows:
        return None
    running = rows[0]['session']
    if running['until'] is not None and running['until']<=now:
        saved = Completed(**{k:running[k] for k in Start.model_fields},end_ms=running['until'])
        _put(db,BOOK,saved.model_dump())
        db.replace(CLOCK,[])
        return None
    return running


def summary(conn):
    start = int(local_now().replace(hour=0,minute=0,second=0,microsecond=0).timestamp()*1000)
    count,minutes,total = conn.execute("""SELECT count(*) FILTER (WHERE today),
        coalesce(sum(duration) FILTER (WHERE today),0),count(*) FROM
        (SELECT json_extract(body,'$.end_ms')>=? AND json_extract(body,'$.end_ms')<? AS today,
        json_extract(body,'$.minutes') AS duration FROM records WHERE collection=?)""",
        (start,start+86400000,BOOK)).fetchone()
    return dict(count=count,minutes=minutes,total=total)


@router.get('')
def listing(q: str=Query('',max_length=120), offset: int=Query(0,ge=0)):
    db = CoreStore()
    with db.transaction() as conn:
        now = timestamp()
        running = clock(db,now)
        totals = summary(conn)
        sql = """SELECT json_extract(body,'$.title'),json_extract(body,'$.minutes'),
            json_extract(body,'$.end_ms') AS stamp FROM records WHERE collection=?
            ORDER BY stamp DESC,position DESC"""
        needle = q.strip().casefold()
        if needle:
            found = [r for r in conn.execute(sql,(BOOK,)) if needle in r[0].casefold()]
            page,total = found[offset:offset+20],len(found)
        else:
            total = totals['total']
            page = conn.execute(sql+' LIMIT 20 OFFSET ?',(BOOK,min(offset,total))).fetchall()
    items = [dict(title=title,minutes=minutes,end=datetime.fromtimestamp(
        stamp/1000,LOCAL_TZ).strftime('%Y-%m-%d %H:%M')) for title,minutes,stamp in page]
    return dict(now=now,active=running,totals=totals,total=total,items=items)


@router.get('/task/{identity}')
def selected(identity: str):
    rows = CoreStore().read_ids('todos',[identity])
    if not rows or rows[0]['status']!='pending':
        raise HTTPException(404,'待办已移除或完成')
    return dict(title=rows[0]['title'])


@router.post('/start')
def start(req: Start):
    db = CoreStore()
    with db.transaction():
        now = timestamp()
        current = clock(db,now)
        if current:
            if (current['id']==req.id and current['minutes']==req.minutes and current['todo_id']==req.todo_id
                    and (req.todo_id or req.title==current['title'])):
                return current
            raise HTTPException(409,'已有专注进行中，请先结束或继续原计时')
        if db.read_ids(BOOK,[req.id]):
            raise HTTPException(409,'这一轮已完成，请重新开始')
        title = selected(req.todo_id)['title'] if req.todo_id else req.title
        if not title:
            raise HTTPException(422,'请填写专注事项')
        session = dict(**req.model_dump(exclude={'title'}),title=title,revision=1,
                       until=now+req.minutes*60000,remaining=None)
        _put(db,CLOCK,dict(id='active',session=session))
        return session


@router.post('/control')
def control(req: Control):
    db = CoreStore()
    with db.transaction():
        now = timestamp()
        row = clock(db,now)
        if not row:
            return {'ended':True}
        if row['id']!=req.id or row['revision']!=req.revision:
            raise HTTPException(409,'计时在其他窗口有变化，请刷新')
        if req.action=='cancel':
            db.replace(CLOCK,[])
            return {'ended':True}
        if req.action=='pause' and row['until'] is not None:
            row.update(remaining=row['until']-now,until=None)
        elif req.action=='resume' and row['remaining'] is not None:
            row.update(until=now+row['remaining'],remaining=None)
        else:
            raise HTTPException(409,'该操作不适用于当前计时状态')
        row['revision']+=1
        _put(db,CLOCK,dict(id='active',session=row))
        return row


def register(registry):
    async def read(task,args):
        db = CoreStore()
        with db.transaction() as conn:
            clock(db,timestamp())
            return summary(conn)
    registry.register(ToolSpec('focus_counts','统计今日已完成的专注轮数、分钟和历史轮数，不含事项名称',Model,'read',read))

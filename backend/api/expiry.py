"""Renewals are standalone, user-confirmed reminders stored with normal todos."""
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..todos import TodoInput, TodoItem, TodoTimePoint, local_now, todo_store
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/expiry')
Kind = Literal['证件','订阅','保修','合同','其他']


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)


class Approval(Model):
    confirmed: Literal[True]
    revision: int = Field(ge=1)


class Request(Model):
    request_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    title: str = Field(min_length=1,max_length=110)
    kind: Kind
    day: date
    advance: Literal[0,1,3,7,14,30,60,90]
    confirmed: Literal[True]


class Renewal(Request):
    revision: int = Field(ge=1)


def category(t):
    return t.source_id.split(':')[1] if (t.source_id or '').startswith('expiry:') else None


def reminders():
    # Unrelated task bodies and attachments stay outside the plugin.
    with todo_store.database.transaction() as conn:
        return [TodoItem.model_validate_json(body) for body, in conn.execute(
            "SELECT body FROM records WHERE collection='todos' AND source_id GLOB 'expiry:*'")]


def snapshot():
    now = local_now().date()
    items = []
    for t in reminders():
        kind = category(t)
        if not kind:
            continue
        day = t.due_at[:10] if t.due_at else None
        left = (date.fromisoformat(day)-now).days if day else None
        status = ('done' if t.status=='completed' else 'unknown' if left is None else
                  'late' if left<0 else 'soon' if left<=30 else 'later')
        items.append(dict(id=t.id,title=t.title,kind=kind,day=day,left=left,status=status,
                          advance_at=next((p.at for p in t.time_points if p.label=='提前办理'),None),
                          revision=t.revision,enabled=t.alarm_enabled,repeat=t.repeat!='none'))
    items.sort(key=lambda t:(t['status']=='done',t['day'] or '9999-12-31'))
    totals = dict(active=sum(t['status']!='done' for t in items),soon=sum(t['status']=='soon' for t in items),
                  late=sum(t['status']=='late' for t in items))
    return items,totals


@router.get('')
def listing(q: str=Query('',max_length=120), status: Literal['active','soon','late','done','all']='active',
            offset: int=Query(0,ge=0)):
    rows,totals = snapshot()
    found = [t for t in rows if (status=='all' or t['status']==status or
             (status=='active' and t['status']!='done')) and q.casefold() in (t['title']+' '+t['kind']).casefold()]
    return dict(items=found[offset:offset+20],total=len(found),totals=totals,today=str(local_now().date()))


def pending(identity,revision):
    task = todo_store.get(identity)
    if not task or not category(task):
        raise HTTPException(404,'到期事项不存在')
    if task.status!='pending' or task.revision!=revision or task.repeat!='none':
        raise HTTPException(409,'事项已更新或已改为重复待办，请先在待办清单中核对')
    return task


def create(req, previous=None):
    if not local_now().date()<=req.day<=date(2099,12,31):
        raise HTTPException(422,'请选择今天至 2099 年之间的到期日')
    early = req.day-timedelta(days=req.advance)
    if early<local_now().date():
        raise HTTPException(422,'提前提醒日已过，请缩短提前天数或仅在到期日提醒')
    points = [TodoTimePoint(label='提前办理',at=str(early))] if req.advance else []
    title = f'【{req.kind}到期】{req.title}'
    key = f"expiry:{req.kind}:{previous or 'new'}:{req.request_id}"
    with todo_store.lock, todo_store.database.transaction():
        for t in reminders():
            if t.source_id==key:
                if (t.title,t.due_at,t.time_points)!=(title,str(req.day),points):
                    raise HTTPException(409,'同一请求内容已变化，请刷新')
                return dict(id=t.id)
            if category(t) and t.status=='pending' and t.title==title and (t.due_at or '')[:10]==str(req.day):
                raise HTTPException(409,'已有同名且同日到期的提醒')
        if previous:
            old = pending(previous,req.revision)
            if old.due_at and str(req.day)<=old.due_at[:10]:
                raise HTTPException(422,'续期日需要晚于原到期日')
            todo_store.complete(old.id)
        data = TodoInput(title=title,due_at=str(req.day),time_points=points,priority_mode='manual',priority='normal')
        return dict(id=todo_store.create(data,source_id=key).id)


@router.post('')
def add(req: Request):
    return create(req)


@router.post('/{identity}/renew')
def renew(identity: str,req: Renewal):
    return create(req,identity)


@router.post('/{identity}/complete')
def finish(identity: str,req: Approval):
    with todo_store.lock, todo_store.database.transaction():
        pending(identity,req.revision)
        todo_store.complete(identity)
        return {'ok':True}


def register(registry):
    async def read(task,args):
        return snapshot()[1]
    registry.register(ToolSpec('expiry_counts','查询待办理、30天内到期和已过期的事项数，不包含名称',Model,'read',read))

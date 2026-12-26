"""Milestones live in the existing goal and todo collections."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..goals import GoalService, EditGoal, GoalInput, Status
from ..todos import TodoInput, TodoItem, is_overdue, local_now
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/roadmap')


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Stage(Model):
    title: str = Field(min_length=1, max_length=180)
    due_on: date


class Plan(Model):
    revision: int = Field(ge=1)
    stages: list[Stage] = Field(min_length=1, max_length=12)
    confirmed: Literal[True]


def snapshot():
    svc = GoalService()
    now = local_now()
    with svc.db.transaction():
        goals = svc.rows(include_archived=True)
        ids = sorted({l['id'] for g in goals for l in g['links'] if l['kind']=='todo'})
        todos = {t['id']: t for i in range(0,len(ids),200)
                 for t in svc.db.read_ids('todos', ids[i:i+200])}
    rows, pending, late = [], set(), set()
    for g in goals:
        steps = []
        for link in g['links']:
            if link['kind']!='todo':
                continue
            t = todos.get(link['id'])
            if not t:
                steps.append(dict(id=link['id'],title='关联待办已移除',due_at=None,status='missing',late=False))
                continue
            overdue = is_overdue(TodoItem.model_validate(t),now)
            if g['status']=='active' and t['status']=='pending':
                pending.add(t['id'])
                if overdue:
                    late.add(t['id'])
            steps.append(dict(id=t['id'],title=t['title'],due_at=t.get('due_at'),status=t['status'],late=overdue))
        steps.sort(key=lambda t:(t['status']!='pending', t['due_at'] or '9999-12-31'))
        rows.append(dict(**{k:g[k] for k in (*GoalInput.model_fields,'revision','id')},steps=steps,
                         done=sum(t['status']=='completed' for t in steps),
                         missing=sum(t['status']=='missing' for t in steps)))
    return rows,dict(active=sum(r['status']=='active' for r in rows),pending=len(pending),late=len(late),
                     completed=sum(r['status']=='completed' for r in rows))


@router.get('')
def listing(q: str=Query('',max_length=120), status: Status | Literal['all']='active', offset: int=Query(0,ge=0)):
    rows, totals = snapshot()
    matches = [r for r in rows if (status=='all' or status==r['status']) and
               q.casefold() in ' '.join([r['title'],r['description'],*(t['title'] for t in r['steps'])]).casefold()]
    return dict(items=matches[offset:offset+20],total=len(matches),totals=totals)


@router.post('/{identity}/milestones',status_code=201)
def add(identity: str, req: Plan):
    svc = GoalService()
    dates = [s.due_on.isoformat() for s in req.stages]
    with svc.todos.lock, svc.db.transaction():
        try:
            row = svc.required(identity)
        except KeyError:
            raise HTTPException(404,'目标不存在') from None
        if row['status']!='active' or row['revision']!=req.revision:
            raise HTTPException(409,'目标已更新或暂停，请刷新后重试')
        if dates!=sorted(dates) or (row['due_on'] and dates[-1]>row['due_on']):
            raise HTTPException(422,'请按日期先后填写，阶段截止日不能晚于目标截止日')
        if len(row['links'])+len(dates)>100:
            raise HTTPException(422,'每个目标最多关联 100 条记录')
        tasks = [TodoInput(title=s.title,due_at=d,notes='目标 · '+row['title']) for s,d in zip(req.stages,dates)]
        try:
            items = svc.todos.create_many(tasks,source_id=f'roadmap:{identity}:{req.revision}')
            goal = {k:row[k] for k in GoalInput.model_fields}
            links = row['links'] + [dict(kind='todo',id=t.id) for t in items]
            svc.edit(identity,EditGoal(expected_revision=req.revision,goal={**goal,'links':links}))
        except ValueError as exc:
            raise HTTPException(409,'请检查重复任务或重新读取目标') from exc
        return dict(created=len(items))


def register(registry):
    async def read(task,args):
        return snapshot()[1]
    registry.register(ToolSpec('roadmap_progress','汇总进行中目标、未完成及逾期任务和已完成目标的数量',Model,'read',read))

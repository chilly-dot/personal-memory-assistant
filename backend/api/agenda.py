"""Read model over real todos, explicit milestones and optional habit plans."""
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from .. import plugins
from ..persistence.core_store import CoreStore
from ..todos import local_now, todo_store
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/agenda')


class Period(BaseModel):
    model_config = ConfigDict(extra='forbid')
    day: date | None = None


def minutes(clock):
    return int(clock[:2]) * 60 + int(clock[3:])


def timeline(day, *, agent=False):
    if not 1900 <= day.year <= 2099:
        raise HTTPException(422, '日期超出范围')
    now = local_now()
    monday = day - timedelta(days=day.weekday())
    week = {str(monday + timedelta(days=i)): [] for i in range(7)}
    linked = 'habits' in plugins.shared_sources('agenda', agent=agent)
    for item in todo_store.list('all'):
        fields = dict(id=item.id, title=item.title, done=item.status == 'completed', revision=item.revision)
        if item.due_at and item.due_at[:10] in week:
            week[item.due_at[:10]].append(dict(**fields, time=item.due_at[11:], kind='todo',
                                               labels=[p.label for p in item.time_points if p.at == item.due_at]))
        for point in item.time_points:
            if point.at != item.due_at and point.at[:10] in week:
                week[point.at[:10]].append(dict(**fields, time=point.at[11:], kind='point', labels=[point.label]))
    if linked:
        plugins.require('habits')
        from .habits import PLANS, planned
        for row in CoreStore().read(PLANS):
            for key, events in week.items():
                if planned(row, date.fromisoformat(key)):
                    events.append(dict(id=row['id'], title=row['name'], time=row['time'], kind='habit',
                                       done=key in row['marks'], labels=[]))
    items = sorted(week[str(day)], key=lambda r: r['time'])
    occupied = {}
    for event in items:
        if event['time'] and not event['done']:
            occupied.setdefault(minutes(event['time']), set()).add(event['id'])
    for event in items:
        event['conflict'] = bool(event['time'] and not event['done'] and any(
            ids - {event['id']} and abs(minutes(event['time']) - at) < 30 for at, ids in occupied.items()))
    slots = []
    for minute in range(8 * 60, 21 * 60, 30):
        if day < now.date() or (day == now.date() and minute <= now.hour * 60 + now.minute):
            continue
        if all(abs(minute - at) >= 30 for at in occupied):
            slots.append(f'{minute//60:02}:{minute%60:02}')
    return dict(day=str(day), linked=linked, items=items, slots=slots,
                week=[dict(day=k, count=len(v)) for k, v in week.items()])


@router.get('')
def listing(day: date | None = None):
    return timeline(day or local_now().date())


def register(registry):
    async def read(task, args):
        result = timeline(Period.model_validate(args).day or local_now().date(), agent=True)
        items = result['items']
        return dict(day=result['day'], count=len(items), done=sum(r['done'] for r in items),
                    conflicts=sum(r['conflict'] for r in items), suggested_times=result['slots'][:6],
                    note='按现有时间点预留30分钟，不代表实际空闲。')
    registry.register(ToolSpec('agenda_summary', '查询某日的安排数量、时间冲突数和建议时段，默认今天',
                               Period, 'read', read))

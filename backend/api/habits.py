"""Private weekly habit plans. A mark records a calendar day, never an inferred action."""
from datetime import date, timedelta
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..mobile_workspace import _put
from ..persistence.core_store import CoreStore
from ..todos import local_now
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/habits')
PLANS = 'habit_plans'
CLOCK = r'^(?:[01][0-9]|2[0-3]):[0-5][0-9]$'


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Plan(Model):
    name: str = Field(min_length=1, max_length=60)
    time: str = Field(pattern=CLOCK)
    weekdays: list[int] = Field(min_length=1, max_length=7)

    @model_validator(mode='after')
    def valid_days(self):
        if not set(self.weekdays) <= set(range(7)) or len(set(self.weekdays)) != len(self.weekdays):
            raise ValueError('请选择有效的星期')
        return self


class Saved(Plan):
    id: str = Field(pattern=r'^[0-9a-f]{32}$')
    revision: int = Field(ge=1)
    start: str
    stop: str | None
    marks: list[str] = Field(max_length=20000)

    @model_validator(mode='after')
    def valid_record(self):
        for key in [self.start, *([self.stop] if self.stop is not None else []), *self.marks]:
            if date.fromisoformat(key).isoformat() != key:
                raise ValueError('日期无效')
        if self.stop is not None and self.stop < self.start:
            raise ValueError('结束日期无效')
        plan = self.model_dump(exclude={'marks'})
        if len(set(self.marks)) != len(self.marks) or any(
            not planned(plan, date.fromisoformat(d)) for d in self.marks
        ):
            raise ValueError('打卡与计划不一致')
        return self


BACKUP = {PLANS: Saved}


class Revision(Model):
    revision: int = Field(ge=1)


class Mark(Revision):
    day: date
    done: bool


class Period(Model):
    day: date | None = None


def planned(row, day):
    return (row['start'] <= str(day) and (not row['stop'] or str(day) < row['stop'])
            and day.weekday() in row['weekdays'])


def days_for(rows, start, length=7):
    days = []
    for i in range(length):
        day = start + timedelta(days=i)
        plans = [r for r in rows if planned(r, day)]
        days.append(dict(day=str(day), planned=len(plans), done=sum(str(day) in r['marks'] for r in plans)))
    return days


def streak(row, today):
    marks = set(row['marks'])
    cursor = min(today, date.fromisoformat(row['stop']) - timedelta(days=1)) if row['stop'] else today
    count = 0
    while str(cursor) >= row['start']:
        if cursor.weekday() in row['weekdays']:
            if str(cursor) in marks:
                count += 1
            elif cursor != today:
                break
        cursor -= timedelta(days=1)
    return count


@router.get('')
def listing(day: date | None = None):
    today = local_now().date()
    selected = day or today
    if not 1900 <= selected.year <= 2099:
        raise HTTPException(422, '日期超出范围')
    rows = CoreStore().read(PLANS)
    week = days_for(rows, selected - timedelta(days=selected.weekday()))
    items = []
    for row in sorted(rows, key=lambda r: (r['time'], r['name'])):
        items.append({**{k: v for k, v in row.items() if k != 'marks'},
                      'scheduled': planned(row, selected), 'done': str(selected) in row['marks'],
                      'streak': streak(row, today), 'total': len(row['marks'])})
    return dict(day=str(selected), today=str(today), earliest=str(today-timedelta(days=29)),
                week=week, items=items)


@router.post('', status_code=201)
def create(req: Plan):
    store = CoreStore()
    with store.transaction():
        rows = store.read(PLANS)
        if any(r['name'].casefold() == req.name.casefold() and not r['stop'] for r in rows):
            raise HTTPException(409, '已有同名习惯，请修改名称')
        row = Saved(**req.model_dump(), id=uuid4().hex, revision=1, start=str(local_now().date()),
                    stop=None, marks=[]).model_dump()
        _put(store, PLANS, row)
        return row


def update(identity, req, archive=False):
    store = CoreStore()
    with store.transaction():
        row = next(iter(store.read_ids(PLANS, [identity])), None)
        if not row:
            raise HTTPException(404, '习惯不存在')
        if row['revision'] != req.revision or row['stop']:
            raise HTTPException(409, '习惯已更新或归档，请刷新')
        today = local_now().date()
        if archive:
            row['stop'] = str(today + timedelta(days=int(str(today) in row['marks'])))
        else:
            if not 0 <= (today - req.day).days < 30 or not planned(row, req.day):
                raise HTTPException(422, '仅能记录最近 30 天内的计划日')
            marks = set(row['marks'])
            (marks.add if req.done else marks.discard)(str(req.day))
            row['marks'] = sorted(marks)
        row['revision'] += 1
        _put(store, PLANS, row)
        return {'revision': row['revision']}


@router.put('/{identity}/mark')
def mark(identity: str, req: Mark):
    return update(identity, req)


@router.post('/{identity}/archive')
def archive(identity: str, req: Revision):
    return update(identity, req, True)


def register(registry):
    async def read(task, args):
        selected = Period.model_validate(args).day or local_now().date()
        return days_for(CoreStore().read(PLANS), selected, 1)[0]
    registry.register(ToolSpec('habit_progress', '查询指定日习惯计划和打卡次数，默认今天，不返回习惯名称',
                               Period, 'read', read))

"""On-demand aggregate reports, computed locally without retaining another copy."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from urllib.parse import quote
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from .. import plugins
from ..memory import semantic_memory
from ..persistence.core_store import CoreStore
from ..todos import LOCAL_TZ, local_now, todo_store
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/weekly')


Window = Literal['calendar', 'rolling']


class Period(BaseModel):
    model_config = ConfigDict(extra='forbid')
    day: date | None = None
    window: Window = 'calendar'


def aggregate(monday, today, timestamps, agent):
    sources = plugins.shared_sources('weekly', agent=agent)
    for pid in sources:
        plugins.require(pid)
    length = min(7, (today-monday).days + 1)
    todos = todo_store.list('all')
    store = CoreStore()
    if 'habits' in sources:
        from .habits import PLANS, days_for
        plans = store.read(PLANS)
    if 'ledger' in sources:
        from .ledger import BOOK
        entries = store.read(BOOK)

    # Store only dates, statuses and counts in the report. Mixed-source reading
    # requires the user's per-source grant (and separate agent grants for AI).
    if 'inbox' in sources:
        from .inbox import ACTIONS, all_sources
        with store.transaction():
            receipts = {r['id'] for r in store.read(ACTIONS)}
            messages = [(r['day'], r['id'] in receipts) for r in all_sources(store)]
    if 'minutes' in sources:
        from .minutes import BOOK as MEETINGS, linked
        by_id = {t.id:dict(status=t.status,source_id=t.source_id) for t in todos}
        meetings = []
        for row in store.read(MEETINGS):
            tasks = linked(row, by_id)
            meetings.append((row['day'], len(row['actions']), len(tasks),
                             sum(t['status']=='completed' for t in tasks.values())))

    def period(start):
        end = start + timedelta(days=length - 1)
        midnight = datetime.combine(start, time.min, tzinfo=LOCAL_TZ)
        base = int(midnight.timestamp() * 1000)
        days = {str(start+timedelta(days=i)): dict(day=str(start+timedelta(days=i)), completed=0,
                added=0, memories=0, pending=0) for i in range(length)}

        def increment(timestamp, field):
            if timestamp is not None and 0 <= (index := (timestamp-base)//86400000) < length:
                days[str(start+timedelta(days=index))][field] += 1

        for stamp in timestamps:
            increment(stamp, 'memories')
        for item in todos:
            increment(item.created_at, 'added')
            if item.status == 'completed':
                increment(item.completed_at, 'completed')
            elif item.due_at and item.due_at[:10] in days:
                days[item.due_at[:10]]['pending'] += 1
        result = {k: sum(d[k] for d in days.values()) for k in ('added', 'completed', 'memories', 'pending')}
        result.update(start=str(start), end=str(end), days=list(days.values()))
        if 'inbox' in sources:
            received = [done for day, done in messages if day in days]
            result['inbox'] = dict(received=len(received), processed=sum(received))
        if 'minutes' in sources:
            records = [v for v in meetings if v[0] in days]
            result['minutes'] = dict(count=len(records), actions=sum(v[1] for v in records),
                                     linked=sum(v[2] for v in records), completed=sum(v[3] for v in records))
        if 'habits' in sources:
            stats = days_for(plans, start, length)
            result['habits'] = {k: sum(d[k] for d in stats) for k in ('planned', 'done')}
        if 'ledger' in sources:
            totals = dict(expense=0, income=0, count=0)
            for row in entries:
                if row['status'] == 'posted' and row['day'] in days:
                    totals[row['kind']] += int(Decimal(row['amount']) * 100)
                    totals['count'] += 1
            result['ledger'] = totals
        if 'diet' in sources:
            from ..diet import diet_store
            with diet_store.transaction() as db:
                rows = diet_store.rows(db, 'diet_entries', status='active', limit=50000, start=start, end=end)
            logged = {(r['day'], r['meal']) for r in rows if r['day'] in days}
            result['diet'] = dict(days=len({d for d, _ in logged}), entries=len(logged))
        return result

    current, previous = period(monday), period(monday-timedelta(days=7))
    if sources != plugins.shared_sources('weekly', agent=agent) or not plugins.enabled('weekly',agent=agent):
        raise HTTPException(403, '周报权限已变化，请刷新后重试')
    return dict(current=current, previous=previous,
                today=str(today), unit='收支按人民币分统计，仅含已确认账目。待办完成按实际完成时间，未完成按当前状态与截止日。')


async def report(day, *, agent=False, window: Window='calendar'):
    today = local_now().date()
    day = day or today
    if day.year < 1900 or (window == 'rolling' and day > today):
        raise HTTPException(422, '请选择今天或过去的日期')
    monday = day - timedelta(days=6 if window == 'rolling' else day.weekday())
    if monday > today or monday.year < 1900:
        raise HTTPException(422, '请选择本周或过去的日期')
    timestamps = [item.created_at for item in await semantic_memory.list_all()]
    data = await run_in_threadpool(aggregate, monday, today, timestamps, agent)
    return dict(**data, window=window, day=str(day if window=='rolling' else monday))


@router.get('')
async def listing(day: date | None = None, window: Window='calendar'):
    return await report(day,window=window)


@router.get('/export.md')
async def export(day: date, window: Window='calendar'):
    data = await report(day,window=window)
    w, p = data['current'], data['previous']
    lines = [f"# 个人周报 · {w['start']} 至 {w['end']}", '',
             f"上周同期为 {p['start']} 至 {p['end']}，按北京时间统计。", '',
             '| 项目 | 本期 | 上周同期 |', '| --- | ---: | ---: |']
    for label, key in [('完成待办','completed'), ('新增待办','added'), ('新增记忆','memories'),
                       ('期间到期且目前未完成','pending')]:
        lines.append(f"| {label} | {w[key]} | {p[key]} |")
    for key, label, fmt in [
        ('inbox', '已处理 / 收到消息', lambda r: f"{r['processed']} / {r['received']}"),
        ('minutes', '会议数（含归档）', lambda r: str(r['count'])),
        ('minutes', '行动项已完成 / 已转待办 / 总数', lambda r: f"{r['completed']} / {r['linked']} / {r['actions']}"),
        ('habits', '打卡次数 / 计划', lambda r: f"{r['done']} / {r['planned']}"),
        ('ledger', '已确认支出', lambda r: f"¥{Decimal(r['expense'])/100:.2f}"),
        ('ledger', '已确认收入', lambda r: f"¥{Decimal(r['income'])/100:.2f}"),
        ('diet', '饮食记录', lambda r: f"{r['days']} 天，{r['entries']} 餐"),
    ]:
        if key in w:
            lines.append(f"| {label} | {fmt(w[key])} | {fmt(p[key])} |")
    lines.extend(['', '## 每日记录', '', '| 日期 | 完成待办 | 新增待办 | 新增记忆 |',
                  '| --- | ---: | ---: | ---: |'])
    lines.extend(f"| {r['day']} | {r['completed']} | {r['added']} | {r['memories']} |" for r in w['days'])
    if 'inbox' in w or 'minutes' in w:
        lines.extend(['', '按消息接收日、会议日期归属，处理及完成进度为导出时的状态。'])
    filename = quote('个人周报-' + w['start'] + '.md')
    return Response('\n'.join(lines) + '\n', media_type='text/markdown', headers={
        'Cache-Control': 'private, no-store',
        'Content-Disposition': f"attachment; filename=weekly-{w['start']}.md; filename*=UTF-8''{filename}"})


def register(registry):
    async def read(task, args):
        req = Period.model_validate(args)
        return await report(req.day, agent=True, window=req.window)
    registry.register(ToolSpec('weekly_summary', '按北京时间自然周或截至指定日期的七天统计待办、记忆及已授权来源，与上周同期比较。默认本周',
                               Period, 'read', read))

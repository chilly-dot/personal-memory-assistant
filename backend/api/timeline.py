"""Build a chronological view without storing a second copy of the records."""
import json
import re
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from .. import plugins
from ..persistence.core_store import CoreStore
from ..todos import LOCAL_TZ
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/timeline')


class Empty(BaseModel):
    model_config = ConfigDict(extra='forbid')


def local_day(ms):
    try:
        return datetime.fromtimestamp(ms/1000,LOCAL_TZ).date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def event_day(value):
    if not value:
        return None
    match = re.fullmatch(r'(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?',value.strip())
    if match:
        try:
            return date(*map(int,match.groups())).isoformat()
        except ValueError:
            pass
    return None


def snapshot(agent=False):
    shared = 'journal' in plugins.shared_sources('timeline',agent=agent)
    if shared:
        plugins.require('journal')
        from .journal import public_titles
    db = CoreStore()
    events = []
    with db.transaction() as conn:
        memories = conn.execute("""SELECT json_extract(body,'$.event_time'),json_extract(body,'$.created_at'),
            substr(coalesce(nullif(json_extract(body,'$.metadata.title'),''),json_extract(body,'$.text')),1,140),
            json_extract(body,'$.tags') FROM records WHERE collection='semantic.long'
            AND coalesce(json_extract(body,'$.metadata.archived'),0) IN (0,'')
            AND coalesce(json_extract(body,'$.metadata.merged_into'),0) IN (0,'')
            AND coalesce(json_extract(body,'$.metadata.preference'),0) IN (0,'') ORDER BY position DESC""")
        for event,created,title,tags in memories:
            day = event_day(event)
            stamp = day or local_day(created)
            if stamp:
                events.append(dict(day=stamp,kind='memory',title=title or '未命名记忆',
                                   label='发生日期' if day else '记录日期',tags=json.loads(tags or '[]')[:10]))
        tasks = conn.execute("""SELECT json_extract(body,'$.completed_at'),json_extract(body,'$.title')
            FROM records WHERE collection='todos' AND status='completed' ORDER BY position DESC""")
        for stamp,title in tasks:
            if day:=local_day(stamp):
                events.append(dict(day=day,kind='todo',title=title,label='完成日期',tags=[]))
        if shared:
            for day,title in public_titles(db):
                events.append(dict(day=day,kind='journal',title=title,label='复盘日期',tags=[]))
    return events,shared


def counts(events):
    return dict(days=len({e['day'] for e in events}),memories=sum(e['kind']=='memory' for e in events),
                completed=sum(e['kind']=='todo' for e in events),journals=sum(e['kind']=='journal' for e in events))


@router.get('')
def listing(q: str=Query('',max_length=120), month: str=Query('',pattern=r'^(?:\d{4}-(?:0[1-9]|1[0-2]))?$'),
            kind: Literal['','memory','todo','journal']='',offset: int=Query(0,ge=0)):
    events,shared = snapshot()
    needle = q.strip().casefold()
    matched = [e for e in events if (not kind or kind==e['kind']) and needle in
               ' '.join([e['day'],e['title'],*e['tags']]).casefold()]
    months = {}
    for e in matched:
        key = e['day'][:7]
        months[key] = months.get(key,0)+1
    rows = sorted([e for e in matched if e['day'].startswith(month)],key=lambda e:e['day'],reverse=True)
    return dict(items=rows[offset:offset+20],total=len(rows),totals=counts(rows),
                months=sorted(months.items(),reverse=True),shared=shared)


def register(registry):
    async def read(task,args):
        return counts(snapshot(agent=True)[0])
    registry.register(ToolSpec('timeline_counts','汇总时间轴日期、记忆、已完成待办和已授权复盘数量',Empty,'read',read))

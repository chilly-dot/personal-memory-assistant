"""Local text-to-minutes drafts. Originals stay outside the saved meeting."""
import re
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .. import plugins
from ..mobile_workspace import _put
from ..persistence.core_store import CoreStore
from ..todos import TodoInput, clean_due, todo_store, local_now
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/minutes')
BOOK = 'meeting_minutes'
ID = r'^[0-9a-f]{32}$'


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Draft(Model):
    day: str
    title: str = Field(min_length=1, max_length=120)

    @field_validator('day')
    @classmethod
    def day_valid(cls, v):
        if date.fromisoformat(v).isoformat() != v or not 1900 <= int(v[:4]) <= 2099:
            raise ValueError('会议日期无效')
        return v


class Transcript(Draft):
    text: str = Field(min_length=1, max_length=60000)


class Action(Model):
    title: str = Field(min_length=1,max_length=180)
    owner: str = Field(default='',max_length=50)
    due_at: str | None = None

    @field_validator('due_at')
    @classmethod
    def validate_due(cls,v):
        return clean_due(v)


class Meeting(Draft):
    id: str = Field(pattern=ID)
    summary: str = Field(min_length=1,max_length=4000)
    decisions: str = Field(default='',max_length=4000)
    actions: list[Action] = Field(max_length=40)

    @model_validator(mode='after')
    def unique(self):
        if len({(a.title,a.owner,a.due_at) for a in self.actions}) != len(self.actions):
            raise ValueError('请合并重复行动项')
        return self


class Saved(Meeting):
    revision: int = Field(ge=1)
    archived: bool
    links: dict[str,str]

    @model_validator(mode='after')
    def valid_links(self):
        if any(i not in {str(n) for n in range(len(self.actions))} or not re.fullmatch(ID,v)
               for i,v in self.links.items()):
            raise ValueError('待办关联无效')
        return self


BACKUP = {BOOK: Saved}


class Revision(Model):
    revision: int = Field(ge=1)


class Convert(Revision):
    selected: list[int] = Field(min_length=1,max_length=12)
    confirmed: Literal[True]


class Archive(Revision):
    archived: bool


def deadline(line, day):
    # Never infer a time of day, a missing year, or a single deadline from a range.
    candidates = re.findall(r'(?<!\d)\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?|今天|明天|后天',line)
    clocks = re.findall(r'(?<!\d)(\d{1,2})[:：](\d{2})(?!\d)',line)
    if len(candidates)!=1 or len(clocks)>1:
        return None
    raw = candidates[0]
    try:
        when = (date.fromisoformat(day) + timedelta(days=['今天','明天','后天'].index(raw))
                if raw in ('今天','明天','后天') else date(*map(int,re.findall(r'\d+',raw))))
        if not clocks:
            return str(when)
        hour, minute = map(int,clocks[0])
        if '下午' in line or '晚上' in line:
            if 1 <= hour < 12:
                hour += 12
        return clean_due(f'{when}T{hour:02}:{minute:02}')
    except ValueError:
        return None


@router.post('/preview')
def preview(req: Transcript):
    decisions, notes, tasks = [], [], []
    for raw in re.split(r'[\n；;。]+',req.text):
        line = re.sub(r'^\s*(?:[-*•]|\d+[.、])?\s*','',raw).strip()
        if not line:
            continue
        decision = re.match(r'^(?:决议|决定|结论|已确认|确定|决策)\s*[:：]?\s*(.+)',line)
        task = re.match(r'^(?:行动项|待办|下一步|跟进|TODO)\s*[:：]\s*(.+)',line,re.I)
        if decision:
            decisions.append(decision[1])
        elif (task or re.match(r'^.{1,20}?负责',line)) and not re.search('取消|无需|不用|不再|暂缓|不负责',line):
            text = task[1] if task else line
            owner = re.match(r'^(?:负责人[:：]\s*)?([\w·]{1,16}?)\s*(?:负责|[：:，,])\s*(.+)',text)
            if owner and not re.search('今天|明天|后天|截止|上午|下午|晚上',owner[1]) and not owner[1].isdigit():
                who, title = owner[1],owner[2]
            else:
                who, title = '',text
            entry = dict(title=title[:180],owner=who,due_at=deadline(line,req.day))
            if entry not in tasks:
                tasks.append(entry)
        else:
            notes.append(line)
    return dict(summary='。'.join((notes or decisions or [req.title])[:4])[:4000],
                decisions='\n'.join(dict.fromkeys(decisions))[:4000], actions=tasks[:40],
                omitted=max(0,len(tasks)-40))


@router.post('',status_code=201)
def save(req: Meeting):
    store = CoreStore()
    with store.transaction():
        old = store.read_ids(BOOK,[req.id])
        if old:
            if Meeting.model_validate({k:old[0][k] for k in Meeting.model_fields})!=req:
                raise HTTPException(409,'这次保存的内容已经变化，请刷新')
            return old[0]
        row = Saved(**req.model_dump(),revision=1,archived=False,links={}).model_dump()
        _put(store,BOOK,row)
        return row


class FromMessage(Model):
    meeting: Meeting
    confirmed: Literal[True]
    posted_at: int = Field(ge=0)


@router.post('/from-inbox/{identity}')
def from_message(identity: str, req: FromMessage):
    """Save the reviewed fields and the one message receipt in a single transaction."""
    with plugins.LOCK:
        if 'inbox' not in plugins.shared_sources('minutes'):
            raise HTTPException(403, '请先在会议纪要权限中允许整理选中的消息')
        plugins.require('inbox')
        from .inbox import ACTIONS, Receipt, lookup
        store = CoreStore()
        with store.transaction():
            row = lookup(store, identity)
            if row['posted_at'] != req.posted_at:
                raise HTTPException(409, '原消息已变化，请重新核对')
            old = store.read_ids(ACTIONS, [identity])
            if old:
                receipt = old[0]
                if (receipt['action'] == 'minutes' and receipt.get('target') == req.meeting.id
                        and store.read_ids(BOOK, [req.meeting.id])):
                    return save(req.meeting)
                raise HTTPException(409, '消息已处理，请在消息中心查看处理结果')
            if store.read_ids(BOOK, [req.meeting.id]):
                raise HTTPException(409, '该纪要编号已使用，请重新核对')
            result = save(req.meeting)
            receipt = Receipt(id=identity, action='minutes', target=req.meeting.id, automatic=False,
                              created=int(local_now().timestamp()*1000))
            _put(store, ACTIONS, receipt.model_dump())
            return result


def source(identity, key):
    return f'minutes:{identity}:{key}'


def linked(row, todos):
    return {key:todos[tid] for key,tid in row['links'].items()
            if tid in todos and todos[tid].get('source_id')==source(row['id'],key)}


def snapshot():
    store = CoreStore()
    with store.transaction():
        rows = store.read(BOOK)
        todos = {r['id']:r for r in store.read('todos')}
    active = [r for r in rows if not r['archived']]
    counts = dict(active=len(active), unassigned=sum(len(r['actions'])-len(r['links']) for r in active),
                  pending=sum(t['status']=='pending' for r in active for t in linked(r,todos).values()))
    return rows,todos,counts


@router.get('/overview')
def overview():
    # The bell needs counts, never the meeting body or task notes.
    with CoreStore().transaction() as db:
        active, unassigned, pending = db.execute("""
            WITH active AS (
                SELECT id, json_array_length(body,'$.actions') AS n,
                       json_extract(body,'$.links') AS links
                FROM records WHERE collection=? AND json_extract(body,'$.archived')=0
            )
            SELECT (SELECT count(*) FROM active),
                   (SELECT coalesce(sum(n),0) FROM active) -
                       (SELECT count(*) FROM active a,json_each(a.links)),
                   (SELECT count(*) FROM active a,json_each(a.links) j
                    WHERE EXISTS (SELECT 1 FROM records t
                                  WHERE t.collection='todos' AND t.id=j.value
                                    AND t.source_id='minutes:'||a.id||':'||j.key AND t.status='pending'))
        """, (BOOK,)).fetchone()
    return dict(active=active, unassigned=unassigned, pending=pending)


@router.get('')
def listing(q: str=Query('',max_length=120), archived: bool=False, offset: int=Query(0,ge=0),
            identity: str | None = Query(None,pattern=ID), start: date | None=None, end: date | None=None,
            follow: Literal['all','pending','unassigned']='all'):
    rows,todos,counts = snapshot()
    if start and end:
        rows = [r for r in rows if str(start)<=r['day']<=str(end)]
        counts = dict(active=len(rows), unassigned=sum(len(r['actions'])-len(r['links']) for r in rows),
                      pending=sum(t['status']=='pending' for r in rows for t in linked(r,todos).values()))
    found = [r for r in reversed(rows) if ((start and end) or r['archived']==archived) and q.casefold() in
             ' '.join([r['title'],r['summary'],r['decisions'],*(a['owner']+' '+a['title'] for a in r['actions'])]).casefold()]
    if follow == 'pending':
        found = [r for r in found if any(t['status']=='pending' for t in linked(r,todos).values())]
    if follow == 'unassigned':
        found = [r for r in found if len(r['actions']) > len(r['links'])]
    if identity:
        found = [r for r in rows if r['id'] == identity]
        if not found:
            raise HTTPException(404, '关联纪要不存在，请检查是否已恢复纪要备份')
    found.sort(key=lambda r:r['day'],reverse=True)
    items = []
    for r in found[offset:offset+20]:
        current = linked(r,todos)
        items.append(dict(**r,states={k:current[k]['status'] if k in current else 'missing' for k in r['links']}))
    return dict(items=items,total=len(found),totals=counts,focused=bool(identity))


def required(store, identity):
    rows = store.read_ids(BOOK,[identity])
    if not rows:
        raise HTTPException(404,'会议不存在')
    return rows[0]


@router.post('/{identity}/todos')
def convert(identity: str, req: Convert):
    store = CoreStore()
    with todo_store.lock, store.transaction():
        row = required(store,identity)
        if row['archived'] or row['revision']!=req.revision:
            raise HTTPException(409,'纪要已归档或更新，请刷新后重试')
        if len(set(req.selected))!=len(req.selected) or any(
                not 0<=i<len(row['actions']) or str(i) in row['links'] for i in req.selected):
            raise HTTPException(409,'选择无效或已生成待办')
        tasks = []
        for i in req.selected:
            a = row['actions'][i]
            tasks.append(TodoInput(title=a['title'], due_at=a['due_at'],
                                   notes=f"会议 · {row['title']}\n负责人 · {a['owner'] or '未指定'}"))
        try:
            items = todo_store.create_many(tasks,source_id='minutes:'+identity,
                                           item_source_ids=[source(identity,i) for i in req.selected])
        except ValueError as exc:
            raise HTTPException(422,'本批待办标题重复，请分开创建') from exc
        row['links'].update({str(i):item.id for i,item in zip(req.selected,items)})
        row['revision'] += 1
        _put(store,BOOK,row)
        return dict(created=len(items))


@router.post('/{identity}/archive')
def archive(identity: str, req: Archive):
    store = CoreStore()
    with store.transaction():
        row = required(store,identity)
        if row['revision']!=req.revision:
            raise HTTPException(409,'会议已更新，请刷新')
        row.update(archived=req.archived,revision=row['revision']+1)
        _put(store,BOOK,row)
        return {'ok':True}


def register(registry):
    async def read(task,args):
        return snapshot()[2]
    registry.register(ToolSpec('minutes_counts','统计会议、未转待办的行动项和待跟进数量，不返回会议原文',Model,'read',read))

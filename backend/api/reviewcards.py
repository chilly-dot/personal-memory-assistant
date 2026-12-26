"""Self-assessed spaced practice. No scheduled job or external model is required."""
from datetime import timedelta
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..memory import semantic_memory
from ..mobile_workspace import _put
from ..persistence.core_store import CoreStore
from ..todos import local_now
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/reviewcards')
CARDS = 'learning_cards'
INTERVALS = (0, 1, 3, 7, 14, 30, 60)


class Empty(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Card(Empty):
    question: str = Field(min_length=1, max_length=280)
    answer: str = Field(min_length=1, max_length=6000)
    deck: str = Field(default='默认卡组', min_length=1, max_length=40)


class Revision(Empty):
    revision: int = Field(ge=1)


class Edit(Card, Revision):
    pass


class Saved(Edit):
    id: str = Field(pattern=r'^[a-f0-9]{32}$')
    stage: int = Field(ge=0, le=len(INTERVALS)-1)
    reviews: int = Field(ge=0)
    last: int = Field(ge=0, le=4102444799999)
    due: int = Field(ge=0, le=4102444799999)
    archived: bool


BACKUP = {CARDS: Saved}


class Grade(Revision):
    rating: Literal['again','hard','good','easy']


class Archive(Revision):
    archived: bool


def stamp(dt):
    return int(dt.timestamp()*1000)


def totals(rows, now):
    active = [r for r in rows if not r['archived']]
    midnight = stamp(now.replace(hour=0, minute=0, second=0, microsecond=0))
    return dict(active=len(active), due=sum(r['due'] <= stamp(now) for r in active),
                studied=sum(midnight <= r['last'] <= stamp(now) for r in rows),
                archived=len(rows)-len(active))


@router.get('')
def listing(mode: Literal['due','all','archived']='due', deck: str=Query('',max_length=40),
            q: str=Query('',max_length=120), offset: int=Query(0, ge=0)):
    now = local_now()
    rows = CoreStore().read(CARDS)
    queue = sorted((r for r in rows if r['archived'] == (mode=='archived')
                    and (mode!='due' or r['due'] <= stamp(now))
                    and (not deck or r['deck']==deck)
                    and q.strip().casefold() in r['question'].casefold()), key=lambda r:(r['due'],r['id']))
    future = [r['due'] for r in rows if not r['archived'] and r['due']>stamp(now) and (not deck or r['deck']==deck)]
    return dict(items=queue[offset:offset+20], total=len(queue), totals=totals(rows,now),
                decks=sorted({r['deck'] for r in rows}), next=min(future,default=None), now=stamp(now))


@router.get('/sources')
async def sources(q: str=Query('',max_length=100)):
    items = await semantic_memory.list_all()
    matches = []
    for item in sorted(items, key=lambda m:m.updated_at, reverse=True):
        title = str(item.metadata.get('title') or item.summary or '').strip()
        if q.strip().casefold() not in (title+' '+item.text).casefold():
            continue
        matches.append(dict(title=title[:160], text=item.text[:6000], truncated=len(item.text)>6000))
        if len(matches)==12:
            break
    return {'items':matches}


def unique(store, req, identity=None):
    if any(r['id'] != identity and not r['archived'] and r['deck']==req.deck
           and r['question'].casefold()==req.question.casefold() for r in store.read(CARDS)):
        raise HTTPException(409,'这个卡组已有同名问题，请编辑原卡或修改问题')


@router.post('',status_code=201)
def create(req: Card):
    store = CoreStore()
    with store.transaction():
        unique(store,req)
        row = Saved(**req.model_dump(), id=uuid4().hex, revision=1, stage=0, reviews=0,
                    last=0, due=stamp(local_now()), archived=False).model_dump()
        _put(store,CARDS,row)
        return row


def update(identity, req):
    store = CoreStore()
    with store.transaction():
        row = next(iter(store.read_ids(CARDS,[identity])),None)
        if not row:
            raise HTTPException(404,'卡片不存在')
        if row['revision'] != req.revision:
            raise HTTPException(409,'卡片已更新，请刷新后重试')
        now = local_now()
        if isinstance(req, Archive):
            if not req.archived:
                unique(store,Saved.model_validate(row),identity)
            row['archived'] = req.archived
        elif row['archived']:
            raise HTTPException(409,'请先恢复已归档的卡片')
        elif isinstance(req, Edit):
            unique(store,req,identity)
            if req.question != row['question'] or req.answer != row['answer']:
                row.update(stage=0, due=stamp(now))
            row.update(req.model_dump(exclude={'revision'}))
        else:
            if row['due'] > stamp(now):
                raise HTTPException(409,'还未到复习时间，请刷新')
            step = {'again':0, 'hard':max(1,row['stage']-1), 'good':row['stage']+1,
                    'easy':row['stage']+2}[req.rating]
            step = min(len(INTERVALS)-1,step)
            gap = timedelta(days=INTERVALS[step]) if step else timedelta(minutes=10)
            row.update(stage=step, last=stamp(now), reviews=row['reviews']+1, due=stamp(now+gap))
        row['revision'] += 1
        _put(store,CARDS,row)
        return row


@router.put('/{identity}')
def edit(identity: str, req: Edit):
    return update(identity,req)


@router.post('/{identity}/grade')
def grade(identity: str, req: Grade):
    return update(identity,req)


@router.post('/{identity}/archive')
def archive(identity: str, req: Archive):
    return update(identity,req)


def register(registry):
    async def read(task, args):
        return totals(CoreStore().read(CARDS),local_now())
    registry.register(ToolSpec('review_progress','查询复习进度，仅返回卡片总数、到期和今日已复习卡数',
                               Empty,'read',read))

"""Account-scoped, revision-checked card collections for optional workspaces."""
import json
import re
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .mobile_workspace import _put
from .persistence.core_store import CoreStore
from .todos import local_now
from .tool_registry import ToolSpec

from .component_registry import CARD_PLUGINS


class Empty(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, strict=True)


class Card(Empty):
    id: str = Field(pattern=r'^[a-f0-9]{32}$')
    revision: int = Field(ge=0)
    title: str = Field(max_length=120)
    text: str = Field(max_length=4000)
    tags: list[Annotated[str, Field(min_length=1, max_length=24)]] = Field(max_length=8)

    @field_validator('tags')
    @classmethod
    def unique(cls, tags):
        return list(dict.fromkeys(tags))


class Stamp(Empty):
    revision: int = Field(ge=1)
    updated: str = Field(max_length=40)
    archived: bool

    @field_validator('updated')
    @classmethod
    def valid_time(cls, value):
        datetime.fromisoformat(value)
        return value


class Change(Empty):
    revision: int = Field(ge=1)


def workspace(pid, edit, saved, group, filters, *, validate=None):
    """Classify on a small projection. Only fetch full bodies for the current page."""
    book = 'cards_' + pid
    router = APIRouter(prefix='/' + pid)

    def scan(conn, selected=None, q='', offset=0):
        today = local_now().date().isoformat()
        counts = dict.fromkeys(['active', *filters, 'archived'], 0)
        matches = []
        # Stored JSON uses ensure_ascii=False. A literal Chinese or numeric fragment
        # can reject misses in SQLite without losing Unicode casefold matches.
        term = q.strip().casefold()
        fragment = max(re.findall(r'[一-鿿0-9]+', term), key=len, default='')
        rows = conn.execute("""
            SELECT id, json_extract(body,'$.archived'), json_extract(body,'$.pinned'),
                   json_extract(body,'$.progress'), json_extract(body,'$.review'),
                   length(json_extract(body,'$.outcome')), json_extract(body,'$.updated'),
                   CASE WHEN ? AND instr(body,?) THEN body END FROM records WHERE collection=?""",
            (bool(term), fragment, book))
        for identity, archived, pinned, progress, review, outcome, updated, body in rows:
            bucket = 'archived' if archived else group(pinned, progress, review, outcome, today)
            counts[bucket] += 1
            if not archived:
                counts['active'] += 1
            if selected != bucket and not (selected == 'active' and not archived):
                continue
            if term:
                if body is None:
                    continue
                card = json.loads(body)
                fields = [card.get(k, '') for k in ('title', 'text', 'url', 'outcome', 'alternatives')]
                if not any(term in s.casefold() for s in [*fields, *card['tags']]):
                    continue
            matches.append((not pinned, review if not outcome else '', updated, identity))
        if selected is None:
            return counts
        matches.sort(key=lambda r: r[2], reverse=True)
        matches.sort(key=lambda r: (r[0], r[1] or '9999'))
        items = [json.loads(conn.execute('SELECT body FROM records WHERE collection=? AND id=?',
                                       (book, row[-1])).fetchone()[0]) for row in matches[offset:offset+20]]
        return dict(items=items, total=len(matches), totals=counts, today=today)

    @router.get('')
    def listing(q: str = Query('', max_length=120), bucket: str = 'active', offset: int = Query(0, ge=0)):
        if bucket not in ('active', 'archived', *filters):
            raise HTTPException(422, '筛选条件无效')
        with CoreStore().transaction() as conn:
            return scan(conn, bucket, q, offset)

    def checked(db, identity, revision):
        rows = db.read_ids(book, [identity])
        if not rows:
            raise HTTPException(404, '记录已不存在')
        if rows[0]['revision'] != revision:
            raise HTTPException(409, '记录已在其他窗口修改，请刷新再试')
        return rows[0]

    def write(db, row):
        row['revision'] += 1
        row['updated'] = local_now().isoformat()
        if validate:
            validate(db, book, row)
        _put(db, book, row)
        return row

    @router.post('')
    def save(req: edit):
        db = CoreStore()
        with db.transaction():
            if req.revision:
                if checked(db, req.id, req.revision)['archived']:
                    raise HTTPException(409, '请先恢复记录')
            elif db.read_ids(book, [req.id]):
                raise HTTPException(409, '记录已保存，请刷新')
            return write(db, dict(**req.model_dump(), archived=False))

    @router.post('/{identity}/{action}')
    def change(identity: str, action: str, req: Change):
        db = CoreStore()
        with db.transaction() as conn:
            row = checked(db, identity, req.revision)
            if action == 'delete' and row['archived']:
                conn.execute('DELETE FROM records WHERE collection=? AND id=?', (book, identity))
                return {'deleted': True}
            if action not in ('archive', 'restore') or row['archived'] != (action == 'restore'):
                raise HTTPException(409, '操作不适用于当前记录')
            row['archived'] = action == 'archive'
            return write(db, row)

    def register(registry):
        async def read(task, args):
            with CoreStore().transaction() as conn:
                return scan(conn)
        registry.register(ToolSpec(pid+'_counts', '仅统计'+CARD_PLUGINS[pid]+'各状态数量，不返回正文', Empty, 'read', read))

    router.save_card = save  # Share validation and revision checks with chat actions.
    return router, {book: saved}, register

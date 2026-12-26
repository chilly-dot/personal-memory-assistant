"""Live, account-scoped references. Neither side owns the other's data."""
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError

from .attachments import canonicalize_attachments, display_items
from ..todo_requests import create_once
from ..todos import TodoInput, TodoItem, is_overdue, local_now, todo_store

router = APIRouter(prefix='/todos')


def _resolve(store, ids):
    """Follow reversible merges without rewriting the link. Missing and cyclic targets stay hidden."""
    rows = {}
    pending = set(ids)
    while pending:
        keys = list(pending)
        for start in range(0, len(keys), 200):
            batch = keys[start:start+200]
            rows.update(dict.fromkeys(batch))
            for row in store.read_ids('semantic.long', batch):
                rows[row['id']] = row
        pending = {rows[k]['metadata'].get('merged_into') for k in keys if rows[k]} - rows.keys() - {None}
    result = {}
    for key in ids:
        row = rows.get(key)
        seen = set()
        while row and row['metadata'].get('merged_into'):
            if row['id'] in seen:
                row = None
                break
            seen.add(row['id'])
            row = rows.get(row['metadata']['merged_into'])
        if row:
            result[key] = row
    return result


def _require(store, key):
    if key not in _resolve(store, [key]):
        raise HTTPException(404, '原记忆不存在或已移入回收站')


def _references(item):
    return list(dict.fromkeys(([item.memory_id] if item.memory_id else []) + item.reference_memory_ids))


def _linked(db):
    """Yield a single row per visible (archive, task), retaining original keys for undo.

    Read identifiers and status only. UNION stops cycles even in imported backups.
    """
    rows = db.execute("""
        WITH RECURSIVE
        refs(task, status, original, current) AS (
            SELECT r.id, r.status, j.value, j.value
            FROM records r, json_each(r.body,'$.reference_memory_ids') j
            WHERE r.collection='todos'
            UNION
            SELECT id, status, json_extract(body,'$.memory_id'),
                   json_extract(body,'$.memory_id')
            FROM records WHERE collection='todos' AND json_extract(body,'$.memory_id') IS NOT NULL
            UNION
            SELECT f.task, f.status, f.original, json_extract(m.body,'$.metadata.merged_into')
            FROM refs f JOIN records m ON m.collection='semantic.long' AND m.id=f.current
            WHERE json_extract(m.body,'$.metadata.merged_into') IS NOT NULL
        )
        SELECT f.current, f.task, f.status, json_group_array(f.original)
        FROM refs f JOIN records m ON m.collection='semantic.long' AND m.id=f.current
        WHERE json_extract(m.body,'$.metadata.merged_into') IS NULL
        GROUP BY f.current, f.task
    """)
    yield from rows


@router.get('/memory-progress')
def progress():
    store = todo_store.database
    result = {}
    with store.transaction() as db:
        for key, _, status, _ in _linked(db):
            counts = result.setdefault(key, dict(total=0, completed=0))
            counts['total'] += 1
            counts['completed'] += int(status == 'completed')
    return result


def _brief(item):
    return dict(id=item.id, title=item.title, revision=item.revision, status=item.status,
                due_at=item.due_at, overdue=is_overdue(item), repeat=item.repeat)


@router.get('/by-memory/{memory_id}')
def related(memory_id: str):
    store = todo_store.database
    with store.transaction() as db:
        target = _resolve(store, [memory_id]).get(memory_id)
        if not target:
            raise HTTPException(404, '记忆不存在或已移入回收站')
        matched = {tid: json.loads(keys) for key, tid, _, keys in _linked(db) if key == target['id']}
        ids, rows = list(matched), []
        for pos in range(0, len(ids), 200):
            for row in store.read_ids('todos', ids[pos:pos+200]):
                item = TodoItem.model_validate(row)
                keys = matched[item.id]
                rows.append(dict(**_brief(item), mirror=item.memory_id in keys,
                                 keys=[k for k in keys if k != item.memory_id]))
    return sorted(rows, key=lambda r: (r['status'] == 'completed', r['due_at'] or '9999'))


@router.get('/{item_id}/memories')
def sources(item_id: str):
    store = todo_store.database
    with store.transaction():
        rows = store.read_ids('todos', [item_id])
        if not rows:
            raise HTTPException(404, '待办不存在')
        item = TodoItem.model_validate(rows[0])
        keys = _references(item)
        resolved = _resolve(store, keys)
    display_items(list({r['id']:r for r in resolved.values()}.values()))
    return dict(revision=item.revision, sources=[
        dict(key=k, mirror=k == item.memory_id, memory=resolved.get(k)) for k in keys])


@router.get('/link-options/{kind}')
def options(kind: Literal['memory', 'todo'], q: str = Query('', max_length=120)):
    # Picker returns short labels only. Keep the main memory and todo lists lazy.
    if kind == 'memory':
        sql = """SELECT id, coalesce(nullif(json_extract(body,'$.metadata.title'),''),
                 substr(json_extract(body,'$.text'),1,60)), null, null FROM records
                 WHERE collection='semantic.long' AND json_extract(body,'$.metadata.merged_into') IS NULL
                 AND instr(lower(coalesce(json_extract(body,'$.metadata.title'),'')||' '||
                 json_extract(body,'$.text')),lower(?)) ORDER BY position DESC LIMIT 30"""
    else:
        sql = """SELECT id,json_extract(body,'$.title'),json_extract(body,'$.revision'),
                 json_extract(body,'$.status') FROM records WHERE collection='todos'
                 AND instr(lower(json_extract(body,'$.title')),lower(?))
                 ORDER BY json_extract(body,'$.status') DESC,position DESC LIMIT 30"""
    with todo_store.database.transaction() as db:
        return [dict(id=k, title=title, revision=rev or 1, status=status)
                for k, title, rev, status in db.execute(sql, (q.strip(),))]


class NewTask(BaseModel):
    memory_id: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=180)
    due_at: str | None = None
    request_id: str = Field(pattern=r'^[a-f0-9]{32}$')


@router.post('/from-memory', status_code=201)
def create(req: NewTask):
    try:
        data = TodoInput(title=req.title, due_at=req.due_at)
    except ValidationError as exc:
        raise HTTPException(422, '请检查待办标题和截止时间') from exc
    with todo_store.lock, todo_store.database.transaction():
        _require(todo_store.database, req.memory_id)
        return create_once(todo_store, data, req.request_id, canonicalize_attachments, reference_id=req.memory_id)


class Change(BaseModel):
    action: Literal['link', 'unlink']
    memory_id: str = Field(min_length=1, max_length=100)
    expected_revision: int = Field(ge=1)
    other_keys: list[str] = Field(default_factory=list, max_length=49)


@router.post('/{item_id}/memories')
def change(item_id: str, req: Change):
    with todo_store.lock, todo_store.database.transaction():
        items = todo_store._read()
        item = next((r for r in items if r.id == item_id), None)
        if item is None:
            raise HTTPException(404, '待办不存在')
        key = req.memory_id
        keys = {key, *req.other_keys}
        if req.other_keys and req.action != 'unlink':
            raise HTTPException(422, '一次只能添加一个关联')
        if item.memory_id in keys:
            raise HTTPException(409, '这是待办同步生成的记忆，不能单独解除')
        ids = item.reference_memory_ids
        if req.action == 'link':
            resolved = _resolve(todo_store.database, [key, *_references(item)])
            if key not in resolved:
                raise HTTPException(404, '原记忆不存在或已移入回收站')
            if any(resolved[k]['id'] == resolved[key]['id'] for k in _references(item) if k in resolved):
                return _brief(item)
            if len(ids) >= 50:
                raise HTTPException(422, '这项待办已关联 50 条记忆')
        elif not keys.intersection(ids):
            return _brief(item)
        if req.expected_revision != item.revision:
            raise HTTPException(409, '待办已变更，请核对后再操作')
        if req.action == 'link':
            ids.append(key)
        else:
            item.reference_memory_ids = [k for k in ids if k not in keys]
        item.updated_at = int(local_now().timestamp() * 1000)
        todo_store._write(items)
        return _brief(item)

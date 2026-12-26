"""Account-local, transactional todo journal. No network calls or model costs."""
from __future__ import annotations

import hashlib
import json

from fastapi import HTTPException


def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS todo_changes (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL, body TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS todo_versions (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, body TEXT)')
    db.execute('''CREATE TABLE IF NOT EXISTS todo_operations (
        device TEXT NOT NULL, operation TEXT NOT NULL, digest TEXT NOT NULL,
        response TEXT NOT NULL, PRIMARY KEY(device,operation))''')


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def journal(db, rows):
    """Called in the SAME transaction as every todos replacement, including restore."""
    schema(db)
    current = {r[0]: r[1] for r in db.execute('SELECT id,body FROM todo_versions')}
    incoming = {row['id']: canonical(row) for row in rows}
    for identity in sorted(current.keys() | incoming.keys()):
        body = incoming.get(identity)
        if identity in current and current[identity] == body:
            continue
        revision = db.execute('INSERT INTO todo_changes(id,body) VALUES (?,?)', (identity, body)).lastrowid
        db.execute('INSERT OR REPLACE INTO todo_versions VALUES (?,?,?)', (identity, revision, body))


def bootstrap(db):
    schema(db)
    if not db.execute('SELECT 1 FROM todo_versions LIMIT 1').fetchone():
        journal(db, [json.loads(r[0]) for r in db.execute("SELECT body FROM records WHERE collection='todos'")])


def _device_todo(body):
    # A todo-only device has no permission to enumerate archive references.
    item = json.loads(body)
    item.pop('reference_memory_ids', None)
    return item


def state(db, identity):
    row = db.execute('SELECT revision,body FROM todo_versions WHERE id=?', (identity,)).fetchone()
    return {'id': identity, 'revision': row[0] if row else 0,
            'todo': _device_todo(row[1]) if row and row[1] else None}


def pull(store, after=0, limit=200):
    with store.database.transaction() as db:
        store._read()  # Run any legacy enrichment before selecting the journal.
        high = db.execute('SELECT coalesce(max(seq),0) FROM todo_changes').fetchone()[0]
        if after > high:
            raise HTTPException(409, '同步游标不属于当前数据源，请重新配对，保留本地未同步修改')
        rows = list(db.execute('SELECT seq,id,body FROM todo_changes WHERE seq>? ORDER BY seq LIMIT ?', (after, limit)))
        cursor = rows[-1][0] if rows else after
        return {'changes': [{'id': r[1], 'revision': r[0], 'todo': _device_todo(r[2]) if r[2] else None} for r in rows],
                'cursor': cursor, 'has_more': cursor < high}


def push(store, device, operation):
    """Replay-safe result and changes commit together; stale writes have no side effects."""
    data = operation.model_dump(mode='json')
    digest = hashlib.sha256(canonical(data).encode()).hexdigest()
    with store.lock, store.database.transaction() as db:
        store._read()
        saved = db.execute('SELECT digest,response FROM todo_operations WHERE device=? AND operation=?',
                           (device, operation.operation_id)).fetchone()
        if saved:
            if saved[0] != digest:
                raise HTTPException(409, '操作标识已被另一份内容使用')
            return json.loads(saved[1])
        before = state(db, operation.item_id)
        exists = before['todo'] is not None
        if before['revision'] != operation.base_revision or (operation.action == 'create' and before['revision']) or (operation.action != 'create' and not exists):
            response = {'ok': False, 'conflict': before, 'operation_id': operation.operation_id}
        else:
            from .todos import TodoInput, TodoItem, TodoPatch
            if operation.action == 'create':
                value = TodoInput.model_validate(operation.values)
                item = TodoItem(**value.model_dump(), id=operation.item_id)
                store._enrich_new(item, value)
                item.series_id = item.id if item.repeat != 'none' else None
                item.anchor_day = int(item.due_at[8:10]) if item.repeat == 'monthly' and item.due_at else None
                items = store._read(); items.append(item); store._write(items)
            elif operation.action == 'update':
                if before['todo'].get('memory_id'):
                    raise HTTPException(409, '关联记忆的待办本轮请在电脑端编辑，手机可以查看或完成')
                store.update(operation.item_id, TodoPatch.model_validate(operation.values))
            elif operation.action == 'complete':
                store.complete(operation.item_id)
            elif operation.action == 'delete':
                # Files/memory links require existing desktop cleanup flow.
                item = before['todo']
                if item.get('attachments') or item.get('memory_id'):
                    raise HTTPException(409, '关联资料的待办请在电脑端删除')
                store.delete(operation.item_id)
            response = {'ok': True, 'item': state(db, operation.item_id), 'operation_id': operation.operation_id}
        db.execute('INSERT INTO todo_operations VALUES (?,?,?,?)', (device, operation.operation_id, digest, canonical(response)))
        return response

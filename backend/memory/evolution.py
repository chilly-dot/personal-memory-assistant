"""User-reviewed corrections. Facts, history and selected todo edits commit together."""
from __future__ import annotations

import copy
from datetime import date
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..persistence.core_store import CoreStore
from .knowledge import fingerprint, history, locks, sources_for
from .schema import MemoryItem, now_ms
from .semantic import semantic_memory

PLANS = 'memory.correction.plans'


class Correction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_updated_at: int
    text: str = Field(min_length=1, max_length=30000)
    effective_from: str
    reason: str = Field(min_length=1, max_length=500)

    @field_validator('text', 'reason')
    @classmethod
    def nonblank(cls, value):
        if not value.strip(): raise ValueError('内容和原因不能为空')
        return value.strip()

    @field_validator('effective_from')
    @classmethod
    def valid_date(cls, value):
        if date.fromisoformat(value).isoformat() != value: raise ValueError('使用 YYYY-MM-DD 日期')
        return value


class TodoChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str
    expected_revision: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=180)
    notes: str | None = Field(default=None, max_length=2000)
    due_at: str | None = None
    repeat: str | None = None
    alarm_enabled: bool | None = None


class ApplyCorrection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    todos: list[TodoChange] = Field(default_factory=list, max_length=50)
    dismiss_suggestions: list[str] = Field(default_factory=list, max_length=50)


def current(db, identity):
    rows = db.read_ids('semantic.long', [identity])
    if not rows or rows[0]['metadata'].get('merged_into'): raise ValueError('记忆已删除或合并，请重新打开')
    return MemoryItem.model_validate(rows[0])


def impacts(db, item):
    """An explicit ID link is certain; lexical overlap is only a review hint."""
    from ..proactive import CARDS, related, source
    todos = []
    primary = source('memory', item.model_dump(mode='json'))
    for row in db.read('todos'):
        if row.get('status') != 'pending': continue
        exact = (row.get('memory_id') == item.id or row.get('id') == item.metadata.get('todo_id')
                 or item.id in row.get('reference_memory_ids', ()))
        possible = related(primary, source('todo', row))
        if exact or possible:
            todos.append({'relation': 'linked' if exact else 'possible', 'item': row,
                          'note': '有明确记忆关联' if exact else '名称可能相关，请自行核对'})
    cards = [r for r in db.read(CARDS) if r.get('status') == 'active' and
             any(e.get('record_id') == item.id and e.get('kind') == 'memory' for e in r.get('evidence', []))]
    return todos, cards


async def preview(identity, value: Correction):
    async with locks.instance():
        db = CoreStore()
        with db.transaction():
            item = current(db, identity)
            if item.metadata.get('preference'): raise ValueError('请在设置中的偏好管理编辑这条偏好')
            if item.updated_at != value.expected_updated_at: raise ValueError('记忆已更新，请重新打开后核对')
            if item.text == value.text: raise ValueError('纠正内容与当前记录相同')
            start = str(item.metadata.get('valid_from') or '')
            if start and value.effective_from < start: raise ValueError('新版本不能早于当前版本生效日期；日期填错可用普通编辑修正')
            if item.metadata.get('valid_to') and value.effective_from >= item.metadata['valid_to']:
                raise ValueError('生效日期超出当前记忆有效期，请先核对有效期')
            todos, cards = impacts(db, item)
            plan = {'id': uuid4().hex, 'memory_id': identity, 'created_at': now_ms(), 'status': 'pending',
                    'signature': fingerprint(item), 'before': item.model_dump(mode='json'),
                    'correction': value.model_dump(), 'todos': todos, 'suggestions': cards}
            rows = db.read(PLANS)
            # Only short-lived uncommitted previews are pruned; committed receipts remain.
            rows = [r for r in rows if r.get('status') == 'applied' or r.get('created_at', 0) > now_ms()-86400000]
            db.replace(PLANS, [*rows, plan])
        return plan


async def apply(identity, value: ApplyCorrection):
    from ..events.bus import bus
    from ..proactive import CARDS, digest
    from ..todos import TodoItem, TodoInput
    async with locks.instance():
        db = CoreStore()
        with db.transaction():
            plans = db.read(PLANS)
            plan = next((r for r in plans if r['id'] == identity), None)
            if not plan: raise ValueError('预览不存在，请重新预览纠正')
            request_hash = digest(value.model_dump())
            if plan['status'] == 'applied':
                if plan['request_hash'] != request_hash: raise ValueError('此预览已应用，不能更改后重复应用')
                return {**plan['result'], 'item': current(db, plan['memory_id']).model_dump(mode='json'), 'replayed': True}
            if now_ms()-plan['created_at'] > 86400000: raise ValueError('预览已过期，请重新预览')
            before = current(db, plan['memory_id'])
            if fingerprint(before) != plan['signature']: raise ValueError('记忆在预览后发生变化，请重新预览')
            allowed = {r['item']['id']: r['item'] for r in plan['todos']}
            todo_rows = db.read('todos'); by_id = {r['id']: r for r in todo_rows}
            if len({r.id for r in value.todos}) != len(value.todos): raise ValueError('待办选择重复')
            for change in value.todos:
                old = by_id.get(change.id)
                if change.id not in allowed or not old or old != allowed[change.id] or old['revision'] != change.expected_revision:
                    raise ValueError('所选待办在预览后被修改，请重新预览；尚未保存任何更改')
                # Only user-edited visible fields change. Priority, attachments and time points stay.
                values = {**old, **change.model_dump(exclude={'expected_revision'}, exclude_unset=True), 'updated_at': max(now_ms(), old['updated_at']+1)}
                TodoInput.model_validate(values)
                updated = TodoItem.model_validate(values)
                if updated.repeat != 'none' and not updated.series_id: updated.series_id = updated.id
                if updated.repeat == 'monthly' and (old.get('repeat') != 'monthly' or updated.due_at != old.get('due_at')):
                    updated.anchor_day = int(updated.due_at[8:10])
                elif updated.repeat != 'monthly': updated.anchor_day = None
                from ..todo_intelligence import enrich
                enrich(updated)
                by_id[change.id] = updated.model_dump(mode='json')
            cards = db.read(CARDS); original_cards = {r['id']: r for r in plan['suggestions']}
            if not set(value.dismiss_suggestions) <= original_cards.keys(): raise ValueError('所选建议不在本次预览中')
            for sid in value.dismiss_suggestions:
                found = next((r for r in cards if r['id'] == sid), None)
                if found != original_cards[sid]: raise ValueError('建议在预览后变化，请重新预览')
                found.update(status='dismissed', dismissed_at=now_ms(), dismiss_reason='用户纠正关联记忆')
            saved = before.model_copy(deep=True); stamp = max(now_ms(), before.updated_at+1)
            old = history(before, '用户纠正前的版本')
            old.update(version_id=uuid4().hex, effective_to=plan['correction']['effective_from'])
            saved.text = plan['correction']['text']; saved.summary = None; saved.vector_id = None; saved.updated_at = stamp
            saved.metadata.update(history=[*before.metadata.get('history', []), old], versioned=True,
                                  valid_from=plan['correction']['effective_from'], correction_reason=plan['correction']['reason'],
                                  sources=[*sources_for(before), {'kind': 'manual_correction', 'source_id': identity,
                                      'quote': saved.text, 'recorded_at': stamp, 'label': '用户纠正', 'confidence': 1.0}],
                                  conflicts=[{**c, 'status': 'resolved', 'resolved_at': stamp} for c in before.metadata.get('conflicts', [])])
            from .importance import score_item
            score_item(saved)
            rows = db.read('semantic.long')
            db.replace('semantic.long', [saved.model_dump(mode='json') if r['id'] == saved.id else r for r in rows])
            if value.todos: db.replace('todos', [by_id[r['id']] for r in todo_rows])
            if value.dismiss_suggestions: db.replace(CARDS, cards)
            result = {'item': saved.model_dump(mode='json'), 'updated_todos': [r.id for r in value.todos],
                      'dismissed_suggestions': value.dismiss_suggestions}
            receipt = {k:plan[k] for k in ('id', 'memory_id', 'created_at')}
            receipt.update(status='applied', request_hash=request_hash,
                           result={k:v for k,v in result.items() if k != 'item'})
            db.replace(PLANS, [receipt if r['id'] == identity else r for r in plans])
        semantic_memory._load()
        await bus.publish({'type': 'write', 'memory_type': 'semantic', 'storage_tier': 'long',
                           'summary': '记忆纠正已保存，旧版本保留', 'data': {'id': saved.id}})
        return result


def version_items(items):
    """Historical retrieval views use retained exact snapshots, never model rewrites."""
    out = []
    for item in items:
        out.append(item)
        if item.metadata.get('merged_into') or not item.metadata.get('versioned'): continue
        for h in item.metadata.get('history', []):
            if not h.get('version_id'): continue
            old = item.model_copy(deep=True)
            old.id = item.id + '~' + h['version_id']; old.text = h['text']; old.summary = None; old.vector_id = None
            old.metadata = copy.deepcopy(h.get('metadata', {}))
            old.metadata.update(versioned=True, version_of=item.id, valid_to=h['effective_to'])
            old.category = h.get('category', item.category); old.tags = h.get('tags', [])
            out.append(old)
    return out

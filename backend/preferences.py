"""Explicit user preferences stored with personal memories, including backup/history."""
from __future__ import annotations

import re
from datetime import date
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator
from .persistence.core_store import CoreStore
from .memory.schema import MemoryItem, now_ms
from .memory.knowledge import history, locks
from .memory.semantic import semantic_memory

SCOPES = {'all': '全部个人对话', 'writing': '写作', 'todos': '待办规划', 'diet': '饮食健身'}


class Preference(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=500)
    scope: Literal['all', 'writing', 'todos', 'diet'] = 'all'
    enabled: bool = True
    valid_until: str | None = None
    expected_updated_at: int | None = None

    @field_validator('text')
    @classmethod
    def nonblank(cls, value):
        if not value.strip(): raise ValueError('偏好不能为空')
        return value.strip()

    @field_validator('valid_until')
    @classmethod
    def expiry(cls, value):
        if value is not None and date.fromisoformat(value).isoformat() != value: raise ValueError('到期日格式无效')
        return value


def listing():
    return [r for r in CoreStore().read('semantic.long') if isinstance(r.get('metadata', {}).get('preference'), dict) and r['metadata']['preference'] and not r['metadata'].get('merged_into')]


async def save(value: Preference, identity=None, *, source_id=None, auto_key=None):
    async with locks.instance():
        db = CoreStore()
        with db.transaction():
            rows = db.read('semantic.long'); before = next((r for r in rows if r['id'] == identity), None)
            if identity and (not before or not before['metadata'].get('preference')): raise ValueError('偏好不存在')
            if before and (value.expected_updated_at is None or value.expected_updated_at != before['updated_at']):
                raise ValueError('偏好已更新，请刷新后重新核对')
            if not before and len([r for r in rows if r.get('metadata', {}).get('preference')]) >= 100:
                raise ValueError('最多保存100条偏好，请先整理已有偏好')
            stamp = max(now_ms(), (before or {}).get('updated_at', 0)+1)
            item = MemoryItem.model_validate(before) if before else MemoryItem(memory_type='semantic', storage_tier='long', text=value.text, category='preference')
            if before: item.metadata['history'] = [*item.metadata.get('history', []), history(item, '用户编辑偏好')]
            item.text = value.text; item.summary = None; item.vector_id = None; item.updated_at = stamp
            item.metadata.update(title='回答与任务偏好', source='explicit-preference', preference={
                'enabled': value.enabled, 'scope': value.scope, 'valid_until': value.valid_until,
                'auto_key': auto_key or item.metadata.get('preference', {}).get('auto_key'),
                'last_used_at': item.metadata.get('preference', {}).get('last_used_at')},
                sources=[*item.metadata.get('sources', []), {'kind': 'user_message' if source_id else 'manual',
                    'source_id': source_id or uuid4().hex, 'quote': value.text, 'recorded_at': stamp, 'label': '明确长期指令' if source_id else '偏好管理中设置'}])
            from .memory.importance import score_item
            score_item(item)
            db.replace('semantic.long', [item.model_dump(mode='json') if r['id'] == identity else r for r in rows] if before else [*rows, item.model_dump(mode='json')])
        semantic_memory._load()
        return item.model_dump(mode='json')


def explicit_instruction(text):
    # Deliberately narrow: only standalone, unquoted, known persistent presentation requests.
    text = text.strip().rstrip('。！!')
    if re.fullmatch(r'(?:以后|今后)(?:请)?(?:回答(?:时)?|回复(?:时)?)(?:请)?先给(?:出)?结论(?:再(?:给|解释|展开)(?:细节|原因|说明)?)?', text): return text
    if re.fullmatch(r'(?:以后|今后)(?:请)?(?:用|使用)(?:中文|英文)(?:回答|回复)', text): return text
    if re.fullmatch(r'(?:以后|今后)(?:请)?(?:回答|回复)(?:简洁|详细)(?:一些|一点)?', text): return text
    return None


async def capture(task):
    if task.get('preference_capture_checked') or task.get('input', {}).get('team_space'): return
    text = explicit_instruction(task['input']['text'])
    if text:
        key = 'reply_order' if '先给' in text else 'reply_language' if re.search('中文|英文',text) else 'reply_detail'
        rows = listing()
        before = next((r for r in rows if r['metadata']['preference'].get('auto_key') == key), None)
        duplicate = next((r for r in rows if r['text'] == text and r['metadata']['preference'].get('enabled')), None)
        if not duplicate:
            task['saved_preference'] = (await save(Preference(text=text, expected_updated_at=before['updated_at'] if before else None),
                before['id'] if before else None, source_id=task['id'], auto_key=key))['id']
    task['preference_capture_checked'] = True


def select(query, *, mark_used=False):
    from .todos import local_now
    today = local_now().date().isoformat(); selected = []
    patterns = {'writing': r'写|文档|论文|汇报|PPT|简历', 'todos': r'待办|提醒|计划|安排|打卡', 'diet': r'饮食|健身|体重|热量|吃|减脂'}
    db = CoreStore()
    with db.transaction():
        rows = db.read('semantic.long')
        for row in rows:
            meta = row.get('metadata', {}); pref = meta.get('preference')
            if not isinstance(pref, dict) or not pref.get('enabled') or meta.get('merged_into'): continue
            if meta.get('archived') or meta.get('owner') in ('other', 'friend', 'colleague', 'other_person'): continue
            if pref.get('valid_until') and pref['valid_until'] < today: continue
            if meta.get('valid_from', '') > today or meta.get('valid_to') and meta['valid_to'] <= today: continue
            if any(c.get('status') == 'pending' for c in meta.get('conflicts', [])): continue
            scope = pref.get('scope', 'all')
            if scope != 'all' and (scope not in patterns or not re.search(patterns[scope], query, re.I)): continue
            selected.append({'id': row['id'], 'text': row['text'], 'scope': scope, 'source': meta.get('sources', [])[-1:]})
            if mark_used: pref['last_used_at'] = now_ms()
            if len(selected) >= 20: break
        if mark_used and selected: db.replace('semantic.long', rows)
    if mark_used and selected: semantic_memory._load()
    return selected

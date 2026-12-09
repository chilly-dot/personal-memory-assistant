"""Account-local category catalogue. IDs survive renaming; reads never invent categories."""
from __future__ import annotations

import json
import re
from uuid import uuid4

from ..runtime_paths import DATA_DIR

DEFAULTS = [
    ('info', '个人信息', '🪪', '#c2a06b'), ('honor', '荣誉奖项', '🏆', '#d9a02f'),
    ('project', '项目经历', '📁', '#ffa45e'), ('work', '工作经历', '💼', '#ee8540'),
    ('skill', '技能证书', '🎓', '#7fae8d'), ('preference', '偏好习惯', '❤️', '#f2884b'),
]
UNCATEGORIZED = {'id': 'other', 'name': '未分类', 'icon': '📌', 'color': '#a8936c', 'fixed': True}


def name(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 50 or any(ord(c) < 32 for c in value):
        raise ValueError('分类名称须为 1～50 个字符，不能包含换行或控制字符')
    return value


def path():
    return DATA_DIR / 'memory-categories.json'


def save(rows):
    from ..persistence.core_store import CoreStore
    CoreStore(DATA_DIR).replace('categories', rows)


def catalogue():
    from ..persistence.core_store import CoreStore
    database = CoreStore(DATA_DIR)
    if database.exists('categories'):
        rows = database.read('categories')
    else:
        rows = [dict(id=key, name=label, icon=icon, color=color, fixed=False)
                for key, label, icon, color in DEFAULTS]
        # Adopt historical/imported custom IDs only once, without rewriting memories.
        from ..persistence.jsonl_store import JsonlStore
        known = {r['id'] for r in rows} | {'other'}
        for item in JsonlStore.read('semantic', 'long'):
            key = item.category
            if key and key not in known:
                rows.append(dict(id=key, name=key, icon='📁', color='#7fae8d', fixed=False))
                known.add(key)
        save(rows)
    return [*rows, dict(UNCATEGORIZED)]


def resolve(value):
    value = (value or 'other').strip()
    rows = catalogue()
    hit = next((r for r in rows if r['id'] == value), None)
    hit = hit or next((r for r in rows if r['name'].casefold() == value.casefold()), None)
    return hit['id'] if hit else None


def require(value):
    identity = resolve(value)
    if identity is None:
        raise ValueError('分类不存在或已删除，请重新选择分类')
    return identity


def validate_name(value, excluding=None):
    value = name(value)
    if value.casefold() in ('all', 'other', '全部', '未分类'):
        raise ValueError('该名称为固定入口，请换一个分类名称')
    if any(r['id'] != excluding and (r['name'].casefold() == value.casefold() or r['id'].casefold() == value.casefold())
           for r in catalogue()):
        raise ValueError('分类名称已存在')
    return value


def transactional(function):
    from functools import wraps
    @wraps(function)
    def wrapped(*args, **kwargs):
        from ..persistence.core_store import CoreStore
        with CoreStore(DATA_DIR).transaction(): return function(*args, **kwargs)
    return wrapped


@transactional
def create(value):
    value = validate_name(value)
    row = dict(id='cat_' + uuid4().hex, name=value, icon='📁', color='#7fae8d', fixed=False)
    save([r for r in catalogue() if not r['fixed']] + [row])
    return row


@transactional
def rename(identity, value):
    if identity == 'other':
        raise ValueError('“未分类”为固定入口，不能修改')
    rows = catalogue()
    row = next((r for r in rows if r['id'] == identity), None)
    if row is None:
        raise ValueError('分类不存在或已删除')
    row['name'] = validate_name(value, excluding=identity)
    save([r for r in rows if not r['fixed']])
    return row


@transactional
def remove(identity):
    if identity == 'other':
        raise ValueError('“未分类”为固定入口，不能删除')
    rows = catalogue()
    if not any(r['id'] == identity for r in rows):
        raise ValueError('分类不存在或已删除')
    save([r for r in rows if r['id'] != identity and not r['fixed']])


def proposal(tool, args):
    if tool not in ('write_memory', 'remember_fact'):
        return None
    value = args.get('category', 'other')
    if resolve(value) is not None:
        return None
    value = validate_name(value)
    return {'name': value, 'reason': args.get('category_reason') or args.get('reason') or '现有分类无法准确归纳这条记忆',
            'fallback': '未分类'}


def restore_plan(raw, mode, memory_rows):
    """Validate before backup mutation; merge equal names without losing category references."""
    if raw is not None:
        incoming = json.loads(raw)['categories']
        if not isinstance(incoming, list):
            raise ValueError('分类备份格式无效')
        cleaned, ids, names = [], set(), set()
        for row in incoming:
            key, label = row['id'], name(row['name'])
            if key == 'other':
                continue
            if (not isinstance(key, str) or not key or len(key) > 100 or key == 'all'
                    or any(ord(c) < 32 for c in key) or key in ids or label.casefold() in names
                    or label.casefold() in ('all', 'other', '全部', '未分类')):
                raise ValueError('分类备份包含重复或无效名称')
            ids.add(key); names.add(label.casefold())
            color = row.get('color', '#7fae8d')
            if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                raise ValueError('分类颜色格式无效')
            icon = str(row.get('icon', '📁'))[:8]
            if any(c in icon for c in '<>"\'&'):
                icon = '📁'
            cleaned.append(dict(id=key, name=label, icon=icon, color=color, fixed=False))
    else:
        # Old backups contain only IDs. Retain known labels and adopt unknown IDs.
        cleaned = [dict(id=k, name=v, icon=i, color=c, fixed=False) for k,v,i,c in DEFAULTS]
    known = {r['id'] for r in cleaned} | {'other'}
    for item in memory_rows:
        key = item.get('category')
        if key and key not in known:
            if not isinstance(key, str) or len(key) > 100:
                raise ValueError('记忆分类ID无效')
            label = name(key[:50])
            if label.casefold() in {r['name'].casefold() for r in cleaned}:
                label = '历史分类 ' + uuid4().hex[:6]
            cleaned.append(dict(id=key, name=label, icon='📁', color='#7fae8d', fixed=False))
            known.add(key)
    if mode == 'replace':
        return cleaned, {}
    rows = [r for r in catalogue() if not r['fixed']]
    remap = {}
    for row in cleaned:
        same_id = next((r for r in rows if r['id'] == row['id']), None)
        same_name = next((r for r in rows if r['name'].casefold() == row['name'].casefold()), None)
        if same_id:
            continue  # A locally renamed stable ID keeps its local name.
        if same_name:
            remap[row['id']] = same_name['id']
        else:
            rows.append(row)
    return rows, remap

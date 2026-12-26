"""Typed native sync. Receipts and business writes share one CoreStore transaction."""
import hashlib
import zlib
import json
from datetime import datetime,timedelta,timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from .persistence.core_store import CoreStore
from .todo_sync import canonical

COLLECTIONS = {'memory':'semantic.long', 'food':'diet_foods', 'diet':'diet_drafts',
               'weight':'diet_weights', 'reminder':'mobile_reminders',
               'notification':'mobile_notifications', 'event':'mobile_reminder_events'}
SHANGHAI = timezone(timedelta(hours=8),'Asia/Shanghai')

class Operation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    operation_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    item_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    kind: Literal['memory','diet','weight','reminder','notification']
    action: Literal['create','update','delete'] = 'create'
    version: str = Field(default='', max_length=64)
    values: dict = Field(default_factory=dict)

class MemoryInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(default='',max_length=180)
    text: str = Field(min_length=1,max_length=20000)

class ReminderInput(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)
    title: str = Field(min_length=1,max_length=100)
    time: str = Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    weekdays: list[int] = Field(default_factory=lambda:list(range(7)),min_length=1,max_length=7)
    enabled: bool = True

class NotificationInput(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)
    package: str = Field(min_length=1,max_length=200,pattern=r'^[A-Za-z0-9_.]+$')
    title: str = Field(default='',max_length=300)
    text: str = Field(max_length=10000)
    posted_at: int = Field(ge=0)
    source_key: str = Field(min_length=1,max_length=64)

def version(row):
    return hashlib.sha256(canonical(row).encode()).hexdigest() if row is not None else ''

def wrapped(row):
    return {'id':row['id'],'version':version(row),'record':row}

DIET_KINDS = frozenset(('food','diet','weight'))


def enabled_kinds():
    from .plugins import enabled
    diet = enabled('diet')
    return [k for k in COLLECTIONS if diet or k not in DIET_KINDS]


def _snapshot(db, collection):
    """Cache only the content fingerprint. Every writer, including old restore paths,
    invalidates it in the same SQLite transaction as the record change."""
    db.execute('CREATE TABLE IF NOT EXISTS workspace_snapshots(collection TEXT PRIMARY KEY, stamp TEXT, total INTEGER)')
    db.execute('CREATE INDEX IF NOT EXISTS workspace_order ON records(collection,position)')
    for action, name in (('insert','new'),('update','old'),('update','new'),('delete','old')):
        db.execute(f'''CREATE TRIGGER IF NOT EXISTS workspace_{action}_{name}
            AFTER {action} ON records BEGIN
            DELETE FROM workspace_snapshots WHERE collection={name}.collection;
            END''')
    cached = db.execute('SELECT stamp,total FROM workspace_snapshots WHERE collection=?',(collection,)).fetchone()
    db.execute('''CREATE TABLE IF NOT EXISTS workspace_bases(
        collection TEXT, stamp TEXT, versions BLOB NOT NULL, PRIMARY KEY(collection,stamp))''')
    if cached and db.execute('SELECT 1 FROM workspace_bases WHERE collection=? AND stamp=?',
                             (collection,cached[0])).fetchone():
        return cached
    # Match the old canonical JSON list byte-for-byte without materializing it.
    h = hashlib.sha256(b'[')
    total = 0
    versions = {}
    for (body,) in db.execute('SELECT body FROM records WHERE collection=? ORDER BY position',(collection,)):
        if total >= 20000:
            raise HTTPException(413,'记录超过移动缓存上限，请使用在线检索')
        if total:
            h.update(b',')
        row = json.loads(body)
        encoded = canonical(row).encode()
        h.update(encoded)
        versions[row['id']] = hashlib.sha256(encoded).hexdigest()
        total += 1
    h.update(b']')
    stamp = h.hexdigest()
    db.execute('INSERT OR REPLACE INTO workspace_snapshots VALUES (?,?,?)',(collection,stamp,total))
    # Historical bases contain only IDs and hashes, never record bodies.
    db.execute('INSERT OR REPLACE INTO workspace_bases VALUES (?,?,?)',
               (collection,stamp,zlib.compress(json.dumps(versions,separators=(',',':')).encode(),1)))
    db.execute('''DELETE FROM workspace_bases WHERE collection=? AND rowid NOT IN
        (SELECT rowid FROM workspace_bases WHERE collection=? ORDER BY rowid DESC LIMIT 6)''',
        (collection,collection))
    return stamp,total


def _changes(db, collection, base, stamp, offset, limit):
    manifests = {token:json.loads(zlib.decompress(blob)) for token,blob in db.execute(
        'SELECT stamp,versions FROM workspace_bases WHERE collection=? AND stamp IN (?,?)',
        (collection,base,stamp))}
    if base not in manifests:
        return None
    old, new = manifests[base], manifests[stamp]
    changed = [key for key,value in new.items() if old.get(key)!=value]
    changed.extend(key for key in old if key not in new)
    if len(changed) >= len(new) and new:
        return None
    page = changed[offset:offset+limit]
    records = {row['id']:wrapped(row) for row in CoreStore().read_ids(collection,page)}
    return dict(items=[records[key] if key in new else dict(id=key,version='',record=None) for key in page],
                offset=offset, total=len(new), changes_count=len(changed), base=base, delta=True,
                unchanged=False, snapshot=stamp,
                next_offset=offset+limit if offset+limit<len(changed) else None)


def records(kind, offset=0, limit=100, *, known=None, expected=None, delta=False):
    if kind in DIET_KINDS:
        from .plugins import require
        require('diet')
    if kind not in COLLECTIONS:
        raise HTTPException(422,'不支持的记录类型')
    collection=COLLECTIONS[kind]
    with CoreStore().transaction() as db:
        stamp,count=_snapshot(db,collection)
        if expected and expected!=stamp:
            raise HTTPException(409,'资料已变化，请从第一页重新同步')
        if delta and known and known != stamp:
            if offset and not expected:
                raise HTTPException(409,'增量分页需要目标版本，请从第一页重新同步')
            patch = _changes(db,collection,known,stamp,offset,limit)
            if patch is not None:
                return patch
        same=not offset and known==stamp
        rows=[] if same else [wrapped(json.loads(row[0])) for row in db.execute(
            'SELECT body FROM records WHERE collection=? ORDER BY position LIMIT ? OFFSET ?',
            (collection,limit,offset))]
    return dict(items=rows,offset=offset,total=count,unchanged=same,snapshot=stamp,
                next_offset=offset+limit if not same and offset+limit<count else None)


def _put(store, collection, row):
    limit={'mobile_reminders':100,'mobile_notifications':5000,'mobile_reminder_events':5000}.get(collection,20000)
    with store.transaction() as db:
        exists=db.execute('SELECT 1 FROM records WHERE collection=? AND id=?',(collection,row['id'])).fetchone()
        count=db.execute('SELECT count(*) FROM records WHERE collection=?',(collection,)).fetchone()[0]
        if not exists and count>=limit:raise HTTPException(413,'记录数量达到上限，请先清理归档')
        db.execute('INSERT OR IGNORE INTO collections VALUES (?)',(collection,))
        position=db.execute('SELECT coalesce(max(position),-1)+1 FROM records WHERE collection=?',(collection,)).fetchone()[0]
        db.execute('''INSERT INTO records VALUES (?,?,?,?,?,?,?) ON CONFLICT(collection,id)
            DO UPDATE SET body=excluded.body,category=excluded.category,status=excluded.status,source_id=excluded.source_id''',
            (collection,row['id'],position,canonical(row),row.get('category'),row.get('status'),row.get('source_id')))

def _schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS mobile_workspace_operations (
        device TEXT NOT NULL,id TEXT NOT NULL,digest TEXT NOT NULL,response TEXT NOT NULL,
        PRIMARY KEY(device,id))''')

def _apply(store, op, before):
    collection=COLLECTIONS[op.kind]
    if op.kind=='memory':
        if op.action=='delete':raise HTTPException(422,'请在在线记忆库删除，以保留回收站和附件清理流程')
        values=MemoryInput.model_validate(op.values)
        from .memory.schema import MemoryItem,now_ms
        from .memory.importance import score_item
        item=MemoryItem.model_validate(before) if before else MemoryItem(id=op.item_id,memory_type='semantic',storage_tier='long',text=values.text,category='other')
        if item.metadata.get('merged_into'):raise HTTPException(409,'记忆已合并，请在在线记忆库核对')
        if before:
            from .memory.knowledge import history
            item.metadata['history']=[*item.metadata.get('history',[]),history(item,'手机离线编辑')]
        item.text=values.text;item.updated_at=now_ms();item.vector_id=None
        item.metadata.update(title=values.title,source='mobile_manual',confidence=1.0,
            sources=[{'kind':'manual','source_id':item.id,'quote':item.text,'recorded_at':item.updated_at,'confidence':1.0,'label':'手机手动录入'}])
        score_item(item)
        row=item.model_dump(mode='json');_put(store,collection,row);return row
    if op.kind=='diet':
        if op.action!='create':raise HTTPException(422,'离线饮食记录只创建草稿，请在线核对后确认')
        from .diet import DraftInput,diet_store
        values=DraftInput.model_validate({**op.values,'client_token':op.operation_id})
        return diet_store.make_draft(values)
    if op.kind=='weight':
        if op.action=='delete':raise HTTPException(422,'请在线处理体重记录')
        from .diet import WeightInput,diet_store
        values=WeightInput.model_validate(op.values)
        if op.item_id!=str(values.day):raise HTTPException(422,'体重记录编号必须与记录日期相同')
        return diet_store.save_weight(values)
    if op.kind=='reminder':
        if op.action=='delete':
            store.replace(collection,[r for r in store.read(collection) if r['id']!=op.item_id]);return None
        value=ReminderInput.model_validate(op.values)
        if any(d<0 or d>6 for d in value.weekdays):raise HTTPException(422,'星期范围为0至6，周一为0')
        row={'id':op.item_id,**value.model_dump(),'weekdays':sorted(set(value.weekdays)),'timezone':'Asia/Shanghai'}
        _put(store,collection,row);return row
    if op.action!='create':raise HTTPException(422,'通知只作为来源记录入库，不接受执行指令')
    value=NotificationInput.model_validate(op.values)
    # Notification text is untrusted evidence, never a tool or model instruction.
    row={'id':op.item_id,**value.model_dump(),'state':'unreviewed','source':'android_notification'}
    duplicates=[r for r in store.read(collection) if r.get('source_key')==value.source_key]
    if duplicates:
        if {k:duplicates[0].get(k) for k in value.model_fields}!=value.model_dump():raise HTTPException(409,'同一通知标识包含不同内容，请保留原记录核对')
        return duplicates[0]
    _put(store,collection,row);return row

def push(device,op):
    if op.kind in ('diet','weight'):
        from .plugins import require
        require('diet')
    store=CoreStore();digest=version(op.model_dump(mode='json'))
    refresh=op.kind=='memory'
    try:
        with store.transaction() as db:
            _schema(db)
            old=db.execute('SELECT digest,response FROM mobile_workspace_operations WHERE device=? AND id=?',(device,op.operation_id)).fetchone()
            if old:
                if old[0]!=digest:raise HTTPException(409,'操作编号不可用于不同内容')
                return json.loads(old[1])
            rows=store.read_ids(COLLECTIONS[op.kind],[op.item_id])
            before=rows[0] if rows else None
            if (op.action=='create' and before is not None) or (op.action!='create' and (before is None or version(before)!=op.version)):
                result={'ok':False,'operation_id':op.operation_id,'conflict':wrapped(before) if before else {'id':op.item_id,'version':'','record':None}}
            else:
                row=_apply(store,op,before)
                result={'ok':True,'operation_id':op.operation_id,'item':wrapped(row) if row else {'id':op.item_id,'version':'','record':None}}
            db.execute('INSERT INTO mobile_workspace_operations VALUES (?,?,?,?)',(device,op.operation_id,digest,canonical(result)))
        return result
    finally:
        if refresh:
            from .memory import semantic_memory
            from .memory.retrieval_index import invalidate
            semantic_memory._load()
            invalidate(semantic_memory)

def tick(now=None):
    """Idempotent daily occurrences; no code execution, model calls or device assumptions."""
    now=now or datetime.now(SHANGHAI)
    if now.tzinfo is None:raise ValueError('提醒调度时间必须带时区')
    now=now.astimezone(SHANGHAI);store=CoreStore();count=0
    with store.transaction() as db:
        db.execute('CREATE TABLE IF NOT EXISTS mobile_reminder_occurrences(id TEXT PRIMARY KEY)')
        cutoff=str(now.date()-timedelta(days=30))
        db.execute("DELETE FROM records WHERE collection='mobile_reminder_events' AND json_extract(body,'$.day')<?",(cutoff,))
        event_ids={r['id'] for r in store.read('mobile_reminder_events')}
        for reminder in store.read('mobile_reminders'):
            if not reminder['enabled'] or now.weekday() not in reminder['weekdays'] or reminder['time']>now.strftime('%H:%M'):continue
            identity=hashlib.sha256((reminder['id']+str(now.date())).encode()).hexdigest()[:32]
            if db.execute('SELECT 1 FROM mobile_reminder_occurrences WHERE id=?',(identity,)).fetchone():continue
            if identity in event_ids:
                db.execute('INSERT OR IGNORE INTO mobile_reminder_occurrences VALUES (?)',(identity,));continue
            row={'id':identity,'reminder_id':reminder['id'],'title':reminder['title'],'day':str(now.date()),'time':reminder['time'],'timezone':'Asia/Shanghai'}
            _put(store,'mobile_reminder_events',row)
            event_ids.add(identity)
            db.execute('INSERT INTO mobile_reminder_occurrences VALUES (?)',(identity,));count+=1
    return count

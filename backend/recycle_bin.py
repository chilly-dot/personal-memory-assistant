"""Account-local reversible UI deletions; attachments remain until explicit purge."""
import copy
import sqlite3
from uuid import uuid4
from fastapi import HTTPException
from .persistence.core_store import CoreStore
from .memory.schema import MemoryItem,Attachment,now_ms
from .todos import todo_store,TodoItem
from .memory import semantic_memory,episodic_memory,working_memory
from .memory.knowledge import locks

COLLECTION='recycle.bin'
MEMORIES={'semantic':(semantic_memory,'semantic.long'),'episodic':(episodic_memory,'episodic.mid'),'working':(working_memory,'working.short')}

def entries():return CoreStore().read(COLLECTION)

def held_attachments(database=None):
    return [Attachment.model_validate(a) for row in (database or CoreStore()).read(COLLECTION) if row.get('state')=='deleted'
            for record in row.get('records',[]) for a in record['body'].get('attachments',[])]

def live_attachment_ids(database=None):
    """Include archived memories and all memory tiers, not only the UI's active list."""
    db=database or CoreStore()
    return {a['file_id'] for collection in ('todos','semantic.long','episodic.mid','working.short')
            for row in db.read(collection) for a in row.get('attachments',[]) if a.get('file_id')}

def listing(kind='all'):
    return sorted([{'id':r['id'],'kind':r['kind'],'title':r['title'],'deleted_at':r['deleted_at'],
                    'records':len(r['records']),'attachments':len({a['file_id'] for x in r['records'] for a in x['body'].get('attachments',[])})}
                   for r in entries() if r.get('state')=='deleted' and (kind=='all' or r['kind']==kind)],key=lambda r:r['deleted_at'],reverse=True)

def refresh_caches():
    from .persistence.jsonl_store import JsonlStore
    from .memory.retrieval_index import invalidate
    from .persistence.vector_store import vector_store
    for name,(service,collection) in MEMORIES.items():
        service._items=JsonlStore.read(*collection.split('.'));invalidate(service)
    vector_store._load()

def family(identity):
    identity=semantic_memory.resolve_id(identity)
    return [r for r in CoreStore().read('semantic.long') if semantic_memory.resolve_id(r['id'])==identity]

def add_snapshot(db,kind,title,records):
    row={'id':uuid4().hex,'kind':kind,'title':title,'deleted_at':now_ms(),'state':'deleted','records':copy.deepcopy(records)}
    db.replace(COLLECTION,[*db.read(COLLECTION),row]);return row['id']


def discard_correction_previews(db, identities):
    # Transient review snapshots must not outlive a deleted memory.
    from .memory.evolution import PLANS
    rows=db.read(PLANS)
    if any(r.get('memory_id') in identities for r in rows):
        db.replace(PLANS,[r for r in rows if r.get('memory_id') not in identities])

async def move_todo(identity,*,store=None,memory=None):
    async with locks.instance():
        store=store or todo_store
        store=store.instance() if hasattr(store,'instance') else store
        memory=memory or semantic_memory
        try:
            with store.lock,store.database.transaction():
                item=store.get(identity)
                if not item:raise HTTPException(404,'待办不存在')
                records=[{'collection':'todos','body':item.model_dump(mode='json')}]
                linked=[]
                if item.memory_id:
                    canonical=memory.resolve_id(item.memory_id)
                    linked=[r.model_dump(mode='json') for r in await memory.list_all(include_archived=True) if memory.resolve_id(r.id)==canonical]
                records.extend({'collection':'semantic.long','body':r} for r in linked)
                recycle_id=add_snapshot(store.database,'todo',item.title,records)
                if linked:await memory.delete(item.memory_id)
                discard_correction_previews(store.database,{r['id'] for r in linked})
                if not store.delete(identity):raise HTTPException(409,'待办已变化，请刷新')
        except BaseException:
            refresh_caches();raise
        return {'deleted':True,'recycle_id':recycle_id}

async def move_memory(mem_type,tier,identity):
    if mem_type not in MEMORIES or MEMORIES[mem_type][1]!=f'{mem_type}.{tier}':raise HTTPException(400,'记忆类型与存储层不匹配')
    async with locks.instance():
        service,collection=MEMORIES[mem_type]
        db=CoreStore()
        try:
            with db.transaction():
                rows=family(identity) if mem_type=='semantic' else db.read_ids(collection,[identity])
                if not rows:raise HTTPException(404,'记忆不存在')
                identity=semantic_memory.resolve_id(identity) if mem_type=='semantic' else identity
                primary=next((r for r in rows if r['id']==identity),rows[0])
                recycle_id=add_snapshot(db,'memory',primary.get('metadata',{}).get('title') or primary.get('text','')[:80],
                                        [{'collection':collection,'body':r} for r in rows])
                if not await service.delete(identity):raise HTTPException(409,'记忆已变化，请刷新')
                if mem_type=='semantic':discard_correction_previews(db,{r['id'] for r in rows})
        except BaseException:
            refresh_caches();raise
        return {'deleted':True,'recycle_id':recycle_id}


async def move_memories(types,*,reset_vectors=False):
    if any(t not in MEMORIES for t in types):raise HTTPException(400,'记忆类型无效')
    async with locks.instance():
        db=CoreStore()
        try:
            with db.transaction():
                records=[{'collection':MEMORIES[t][1],'body':r} for t in types for r in db.read(MEMORIES[t][1])]
                identity=add_snapshot(db,'memory','批量清空的记忆',records) if records else None
                for t in types:await MEMORIES[t][0].clear()
                if 'semantic' in types:discard_correction_previews(db,{r['body']['id'] for r in records if r['collection']=='semantic.long'})
                if reset_vectors:
                    from .persistence.vector_store import vector_store
                    vector_store.clear()
        except BaseException:
            refresh_caches();raise
        return identity

async def restore(identity):
    async with locks.instance():
        db=CoreStore()
        try:
            with todo_store.lock,db.transaction():
                rows=db.read(COLLECTION);row=next((r for r in rows if r['id']==identity),None)
                if not row:raise HTTPException(404,'回收记录不存在')
                if row['state']=='restored':return {'restored':True,'already_restored':True}
                if row['state']!='deleted':raise HTTPException(409,'该记录已被永久清理')
                records=copy.deepcopy(row['records'])
                groups={}
                for record in records:
                    groups.setdefault(record['collection'],[]).append(record['body'])
                for collection,incoming in groups.items():
                    current=db.read(collection);used_ids={r['id'] for r in current}
                    used_sources={r.get('source_id') for r in current if r.get('source_id')} if collection=='todos' else set()
                    for body in incoming:
                        if body['id'] in used_ids or (collection=='todos' and body.get('source_id') and body['source_id'] in used_sources):raise HTTPException(409,'原记录标识已被使用，为避免覆盖，未恢复任何内容')
                        used_ids.add(body['id'])
                        if collection=='todos' and body.get('source_id'):used_sources.add(body['source_id'])
                for record in records:
                    collection=record['collection'];body=record['body']
                    body['updated_at']=max(now_ms(),body.get('updated_at',0)+1)
                    if collection=='todos':body['revision']=body.get('revision',1)+1;TodoItem.model_validate(body)
                    else:
                        body['vector_id']=None  # The derived index may have changed since deletion.
                        if collection=='semantic.long':
                            from .memory.categories import resolve
                            body['category']=resolve(body.get('category')) or 'other'
                        MemoryItem.model_validate(body)
                for collection,incoming in groups.items():db.replace(collection,[*db.read(collection),*incoming])
                row.update(state='restored',restored_at=now_ms(),records=[],title='');db.replace(COLLECTION,rows)
        except sqlite3.IntegrityError as exc:
            refresh_caches();raise HTTPException(409,'存在冲突，未恢复任何内容') from exc
        except BaseException:
            refresh_caches();raise
        refresh_caches()
        return {'restored':True,'records':len(records)}

async def purge(identity):
    async with locks.instance():
        db=CoreStore()
        with db.transaction():
            rows=db.read(COLLECTION);row=next((r for r in rows if r['id']==identity),None)
            if not row:raise HTTPException(404,'回收记录不存在')
            if row['state']=='purged':return {'purged':True}
            if row['state']!='deleted':raise HTTPException(409,'该记录已经恢复')
            attachments=[Attachment.model_validate(a) for r in row['records'] for a in r['body'].get('attachments',[])]
            row.update(state='purged',records=[],title='',purged_at=now_ms());db.replace(COLLECTION,rows)
        from .todo_memory import cleanup_unreferenced_files
        await cleanup_unreferenced_files(attachments)
        return {'purged':True}


def backup_rows(categories):
    kinds=({'todo'} if 'todos' in categories else set())|({'memory'} if 'memory' in categories else set())
    return [r for r in entries() if r['kind'] in kinds]


def restore_backup(database,value,categories,mode):
    if not isinstance(value,list):raise ValueError('回收站备份必须为列表')
    kinds=({'todo'} if 'todos' in categories else set())|({'memory'} if 'memory' in categories else set())
    fresh=[]
    for row in value:
        if not isinstance(row,dict) or row.get('kind') not in {'todo','memory'} or row.get('state') not in {'deleted','restored','purged'}:raise ValueError('回收站备份格式无效')
        if row['kind'] not in kinds:continue
        if not isinstance(row.get('id'),str) or not row['id'] or not isinstance(row.get('records'),list) or not isinstance(row.get('deleted_at'),int):raise ValueError('回收站记录无效')
        seen=set()
        for record in row['records']:
            collection=record.get('collection');body=record.get('body',{})
            allowed={'todos','semantic.long'} if row['kind']=='todo' else {c for _,c in MEMORIES.values()}
            if collection not in allowed:raise ValueError('回收站集合无效')
            checked=TodoItem.model_validate(body) if collection=='todos' else MemoryItem.model_validate(body)
            key=(collection,checked.id)
            if key in seen:raise ValueError('回收站记录重复')
            seen.add(key)
        if row['state']=='deleted' and not row['records']:raise ValueError('回收站记录内容缺失')
        fresh.append(row)
    current=[r for r in database.read(COLLECTION) if mode!='replace' or r['kind'] not in kinds]
    existing={r['id'] for r in current}
    database.replace(COLLECTION,current+[r for r in fresh if r['id'] not in existing])

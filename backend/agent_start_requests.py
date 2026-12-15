"""Persist a start receipt with the task before any model is launched."""
import asyncio,hashlib,json
from fastapi import HTTPException
from .runtime_paths import ScopedProxy
locks=ScopedProxy(asyncio.Lock)
def digest(payload):return hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def schema(db):db.execute('CREATE TABLE IF NOT EXISTS agent_start_receipts (id TEXT PRIMARY KEY,request_hash TEXT NOT NULL,task_id TEXT NOT NULL)')
def lookup(store,identity,request_hash=None):
    with store.connection() as db:
        schema(db);row=db.execute('SELECT request_hash,task_id FROM agent_start_receipts WHERE id=?',(identity,)).fetchone()
        if not row:
            restored=db.execute("SELECT body FROM tasks WHERE json_extract(body,'$.start_request.id')=?",(identity,)).fetchone()
            if not restored:return None
            task=json.loads(restored[0]);row=(task['start_request']['hash'],task['id'])
        if request_hash is not None and row[0]!=request_hash:raise HTTPException(409,'同一启动标识对应的内容不同，请先核对原任务')
        raw=db.execute('SELECT body FROM tasks WHERE id=?',(row[1],)).fetchone()
        if not raw:raise HTTPException(409,'原启动记录已移除或被备份替换，不会重新创建，请核对任务历史')
        task=json.loads(raw[0])
    if task['status']=='created':
        task.update(status='interrupted',error='任务已登记，但启动未完成；请核对后手动继续，不会自动重放')
        store.save(task)
    return task
def reserve(store,task,identity,request_hash):
    from . import stream_journal
    if task.get('kind')=='conversation':
        from .conversation_history import upgrade_task
        upgrade_task(task)
    task['start_request']={'id':identity,'hash':request_hash}
    with store.connection() as db:
        schema(db)
        db.execute('INSERT INTO agent_start_receipts VALUES (?,?,?)',(identity,request_hash,task['id']))
        db.execute('INSERT INTO tasks VALUES (?,?)',(task['id'],json.dumps(task,ensure_ascii=False)))
        if task.get('kind')=='conversation':
            from .conversation_history import record_task
            record_task(db,task)
        state=stream_journal.record_task(db,store,task)
    stream_journal.publish(store,task['id'],state)

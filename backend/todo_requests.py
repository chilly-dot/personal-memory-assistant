"""Durable receipts for manual create retries, committed with the todo itself."""
import hashlib
import json
from fastapi import HTTPException
from .todos import TodoInput


def create_once(store, data, request_id, canonicalize):
    if not request_id:
        data.attachments = canonicalize(data.attachments)
        return store.create(data).model_dump(mode='json')
    payload = data.model_dump(mode='json')
    digest = hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    with store.lock, store.database.transaction() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS todo_create_receipts (
            request_id TEXT PRIMARY KEY, digest TEXT NOT NULL, result TEXT NOT NULL)''')
        receipt = db.execute('SELECT digest,result FROM todo_create_receipts WHERE request_id=?',(request_id,)).fetchone()
        if receipt:
            if receipt[0] != digest: raise HTTPException(409,'这次保存的内容已经改变，请先核对原保存结果')
            return json.loads(receipt[1])
        source = 'manual-request:'+request_id
        if any(row.get('source_id')==source for row in store.database.read('todos')):
            raise HTTPException(409,'原待办已存在但保存凭据不完整，请先查看列表核对，未新增记录')
        data.attachments = canonicalize(data.attachments)
        result = store.create(data,source_id=source).model_dump(mode='json')
        db.execute('INSERT INTO todo_create_receipts VALUES (?,?,?)',(request_id,digest,json.dumps(result,ensure_ascii=False)))
        return result

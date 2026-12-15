import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException
from fastapi.testclient import TestClient
from backend.main import app
from backend.todos import TodoInput,TodoPatch,TodoStore
from backend.todo_requests import create_once

class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.store=TodoStore(self.root/'todos.json')
    def tearDown(self):self.temp.cleanup()
    def save(self,title='原内容',key='a'*32):return create_once(self.store,TodoInput(title=title),key,lambda x:x)
    def test_retry_after_edit_or_delete_does_not_recreate(self):
        initial=self.save();self.store.update(initial['id'],TodoPatch(title='已编辑'))
        self.assertEqual(self.save(),initial);self.assertEqual(self.store.get(initial['id']).title,'已编辑')
        self.store.delete(initial['id']);self.assertEqual(self.save(),initial);self.assertEqual(self.store.list('all'),[])
    def test_changed_payload_conflicts_and_distinct_keys_allow_same_title(self):
        self.save()
        with self.assertRaises(HTTPException) as e:self.save('修改内容')
        self.assertEqual(e.exception.status_code,409);self.save(key='b'*32);self.assertEqual(len(self.store.list()),2)
    def test_failure_rolls_back_todo_and_receipt(self):
        with self.assertRaises(RuntimeError):
            with self.store.database.transaction():self.save();raise RuntimeError('interrupted')
        self.assertEqual(self.store.list(),[]);self.save();self.assertEqual(len(self.store.list()),1)
    def test_concurrent_replays_and_store_restart(self):
        with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(lambda _:self.save(),range(12)))
        self.assertTrue(all(r==rows[0] for r in rows));self.assertEqual(len(self.store.list()),1)
        fresh=TodoStore(self.root/'todos.json');self.assertEqual(create_once(fresh,TodoInput(title='原内容'),'a'*32,lambda x:x),rows[0])
    def test_retry_never_revalidates_removed_attachments(self):
        initial=self.save()
        def fail(_):raise ValueError('file removed')
        self.assertEqual(create_once(self.store,TodoInput(title='原内容'),'a'*32,fail),initial)
    def test_restored_todo_without_receipt_is_not_duplicated(self):
        self.save()
        with self.store.database.transaction() as db:db.execute('DELETE FROM todo_create_receipts')
        with self.assertRaises(HTTPException) as error:self.save()
        self.assertEqual(error.exception.status_code,409);self.assertEqual(len(self.store.list()),1)
    def test_account_api_isolation_and_legacy_compatibility(self):
        with patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),patch('backend.accounts.ROOT_DATA_DIR',self.root):
            with TestClient(app) as c:
                c.post('/api/auth/register',json={'username':'ReceiptAlice','password':'synthetic-pass'})
                self.assertEqual(c.get('/api/todos/save-capabilities').json()['manual_create_receipts'],1)
                body={'title':'合成事项','request_id':'a'*32}
                first=c.post('/api/todos',json=body);self.assertEqual(first.status_code,201,first.text)
                self.assertEqual(c.post('/api/todos',json=body).json(),first.json())
                self.assertEqual(c.post('/api/todos',json={**body,'title':'不同内容'}).status_code,409)
                c.post('/api/auth/register',json={'username':'ReceiptBob','password':'synthetic-pass'})
                second=c.post('/api/todos',json=body);self.assertNotEqual(second.json()['id'],first.json()['id'])
                self.assertEqual(c.post('/api/todos',json={'title':'旧客户端无请求标识'}).status_code,201)
                self.assertEqual(c.post('/api/todos',json={**body,'request_id':'invalid'}).status_code,422)

if __name__=='__main__':unittest.main()

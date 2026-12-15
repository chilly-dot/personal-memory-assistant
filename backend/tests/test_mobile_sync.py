"""Synthetic Phase 1 protocol, auth, journal and offline replay tests."""
import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from backend.main import app
from backend import devices, todo_sync
from backend.runtime_paths import account_scope
from backend.todos import TodoStore, TodoInput, TodoPatch
from backend.api.mobile import Operation


class MobileSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patches = [patch('backend.runtime_paths.ROOT_DATA_DIR', self.root), patch('backend.accounts.ROOT_DATA_DIR', self.root),
                        patch.object(app.state, 'allow_legacy_test_access', False)]
        for p in self.patches: p.start()
        self.desktop = TestClient(app); self.phone = TestClient(app)
        response = self.desktop.post('/api/auth/register', json={'username':'MobileAlice','password':'synthetic-pass'})
        self.assertEqual(response.status_code, 200, response.text)
        self.account = response.json()['account']['id']
        self.pair = None

    def tearDown(self):
        self.desktop.close(); self.phone.close()
        for p in reversed(self.patches): p.stop()
        self.temp.cleanup()

    def pair_phone(self):
        invitation = self.desktop.post('/api/devices/invitations').json()
        r = self.phone.post('/api/mobile/claim', json={'code':invitation['code'], 'name':'Synthetic Android'})
        self.assertEqual(r.status_code, 201, r.text)
        self.pair = r.json()
        self.phone.headers['Authorization'] = 'Bearer '+self.pair['token']
        return invitation

    def approve(self):
        r = self.desktop.post('/api/devices/'+self.pair['device_id']+'/approve', json={'verification':self.pair['verification']})
        self.assertEqual(r.status_code, 200, r.text)

    def operation(self, action='create', item=None, revision=0, **values):
        return {'operation_id':uuid4().hex, 'item_id':item or uuid4().hex, 'base_revision':revision, 'action':action, 'values':values}

    def push(self, operation): return self.phone.post('/api/mobile/todos/operations', json=operation)

    def test_pair_approval_revoke_and_narrow_token_scope(self):
        self.assertEqual(self.phone.get('/api/mobile/status').status_code, 401)
        invite = self.pair_phone()
        self.assertEqual(self.phone.get('/api/mobile/status').json()['state'], 'pending')
        self.assertEqual(self.phone.get('/api/mobile/todos/changes').status_code, 403)
        self.assertEqual(self.phone.post('/api/mobile/claim', json={'code':invite['code'],'name':'replay'}).status_code, 401)
        self.assertEqual(self.desktop.post('/api/devices/'+self.pair['device_id']+'/approve', json={'verification':'notnum'}).status_code, 422)
        self.approve()
        self.assertEqual(self.phone.get('/api/mobile/todos/changes').status_code, 200)
        for path in ['/api/todos','/api/settings','/api/devices','/api/conversation-agent/tasks']:
            self.assertEqual(self.phone.get(path).status_code, 401, path)
        self.assertEqual(self.phone.post('/api/mobile/unknown').status_code, 403)
        self.desktop.delete('/api/devices/'+self.pair['device_id'])
        self.assertEqual(self.phone.get('/api/mobile/status').status_code, 401)
        raw = (self.root/'devices.sqlite3').read_bytes()
        self.assertNotIn(self.pair['token'].encode(), raw)
        self.assertNotIn(invite['code'].encode(), raw)

    def test_phone_create_desktop_edit_phone_complete_and_replay(self):
        self.pair_phone(); self.approve()
        op = self.operation(title='手机离线创建', notes='synthetic')
        first = self.push(op); self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(self.push(op).json(), first.json())
        rows = self.desktop.get('/api/todos').json()
        self.assertEqual(len(rows), 1); self.assertEqual(rows[0]['id'], op['item_id'])
        self.desktop.patch('/api/todos/'+op['item_id'], json={'title':'电脑修改'})
        changes = self.phone.get('/api/mobile/todos/changes').json()
        latest = changes['changes'][-1]
        self.assertEqual(latest['todo']['title'], '电脑修改')
        done = self.push(self.operation('complete', op['item_id'], latest['revision']))
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(self.desktop.get('/api/todos?status=completed').json()[0]['id'], op['item_id'])

    def test_stale_offline_edit_keeps_both_and_requires_new_operation(self):
        self.pair_phone(); self.approve()
        op = self.operation(title='原始内容'); initial = self.push(op).json()['item']
        self.desktop.patch('/api/todos/'+op['item_id'], json={'notes':'电脑保留'})
        offline = self.operation('update', op['item_id'], initial['revision'], title='手机离线修改')
        conflict = self.push(offline)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()['conflict']['todo']['notes'], '电脑保留')
        self.assertEqual(self.push(offline).json(), conflict.json())
        resolved = self.operation('update', op['item_id'], conflict.json()['conflict']['revision'], title='手机离线修改')
        self.assertEqual(self.push(resolved).status_code, 200)
        self.assertEqual(self.desktop.get('/api/todos').json()[0]['notes'], '电脑保留')

    def test_delete_tombstone_blocks_stale_resurrection(self):
        self.pair_phone(); self.approve()
        op = self.operation(title='删除测试'); initial = self.push(op).json()['item']
        self.desktop.delete('/api/todos/'+op['item_id'])
        stale = self.push(self.operation('update', op['item_id'], initial['revision'], title='不能复活'))
        self.assertEqual(stale.status_code, 409); self.assertIsNone(stale.json()['conflict']['todo'])
        self.assertIsNone(self.phone.get('/api/mobile/todos/changes').json()['changes'][-1]['todo'])
        self.assertEqual(self.push(self.operation('create', op['item_id'], 0, title='复用ID')).status_code, 409)

    def test_account_isolation_and_no_cookie_fallback(self):
        self.pair_phone(); self.approve()
        self.push(self.operation(title='Alice private'))
        self.desktop.post('/api/auth/register', json={'username':'MobileBob','password':'synthetic-pass'})
        self.assertEqual(self.desktop.get('/api/devices').json()['devices'], [])
        self.assertEqual(self.desktop.delete('/api/devices/'+self.pair['device_id']).status_code, 404)
        self.desktop.post('/api/todos', json={'title':'Bob private'})
        titles = [r['todo']['title'] for r in self.phone.get('/api/mobile/todos/changes').json()['changes'] if r['todo']]
        self.assertEqual(titles, ['Alice private'])
        self.assertEqual(self.desktop.get('/api/mobile/status').status_code, 401)

    def test_idempotency_payload_mismatch_and_field_rejection(self):
        self.pair_phone(); self.approve()
        op = self.operation(title='一次'); self.push(op)
        op['values']['title'] = '另一次'
        self.assertEqual(self.push(op).status_code, 409)
        for values in [{'attachments':[{'file_id':'private'}]}, {'title':' '}, {'title':None}, {'status':'completed'}, {'title':'x'*181}]:
            self.assertEqual(self.push(self.operation('update', op['item_id'], 1, **values)).status_code, 422, values)
        self.assertEqual(self.phone.get('/api/mobile/todos/changes?after=-1').status_code, 422)
        self.assertEqual(self.phone.get('/api/mobile/todos/changes?after=999999').status_code, 409)

    def test_expiry_origin_and_http_remote_rejection(self):
        self.pair_phone(); self.approve()
        self.assertEqual(self.phone.get('/api/mobile/status',headers={'Origin':'https://evil.example'}).status_code, 403)
        with patch('backend.devices.time.time', return_value=time.time()+91*86400):
            self.assertEqual(self.phone.get('/api/mobile/status').status_code, 401)
        remote = TestClient(app, base_url='http://192.0.2.1:8000')
        self.assertEqual(remote.post('/api/mobile/claim',json={'code':'a'*32,'name':'Android'}).status_code, 403)

    def test_expired_invitation_and_wrong_verification(self):
        invitation = self.desktop.post('/api/devices/invitations').json()
        with patch('backend.devices.time.time', return_value=time.time()+301):
            self.assertEqual(self.phone.post('/api/mobile/claim',json={'code':invitation['code'],'name':'Android'}).status_code, 401)
        self.pair_phone()
        wrong = '000000' if self.pair['verification'] != '000000' else '111111'
        self.assertEqual(self.desktop.post('/api/devices/'+self.pair['device_id']+'/approve',json={'verification':wrong}).status_code, 409)

    def test_journal_atomic_rollback_restore_and_pagination(self):
        store = TodoStore(self.root/'isolated'/'todos.json')
        item = store.create(TodoInput(title='起点'))
        before = todo_sync.pull(store)
        with self.assertRaises(RuntimeError):
            with store.database.transaction():
                store.update(item.id, TodoPatch(title='应回滚'))
                raise RuntimeError('synthetic interruption')
        self.assertEqual(todo_sync.pull(store), before)
        for i in range(5): store.update(item.id,TodoPatch(notes=str(i)))
        changes = []; cursor = 0
        while True:
            page = todo_sync.pull(store,cursor,2); changes.extend(page['changes']); cursor=page['cursor']
            if not page['has_more']: break
        self.assertEqual(len(changes),6)
        store.database.replace('todos', [])
        self.assertIsNone(todo_sync.pull(store,cursor)['changes'][0]['todo'])

    def test_concurrent_same_operation_commits_once(self):
        store = TodoStore(self.root/'concurrent'/'todos.json')
        op = Operation.model_validate(self.operation(title='并发重放'))
        def run(_): return todo_sync.push(store,'synthetic-device',op)
        with ThreadPoolExecutor(max_workers=4) as pool: results=list(pool.map(run, range(12)))
        self.assertTrue(all(row == results[0] for row in results))
        self.assertEqual(len(store.list('all')),1)
        self.assertEqual(len(todo_sync.pull(store)['changes']),1)

    def test_https_hub_and_repeating_completion(self):
        with patch.dict(os.environ, {'PM_SERVER_MODE':'1','PM_SERVER_ORIGINS':'https://hub.example','PM_MODEL_ORIGINS':'https://api.deepseek.com'}):
            hub = TestClient(app, base_url='https://hub.example')
            response = hub.post('/api/auth/register',json={'username':'HubOwner','password':'synthetic-pass'})
            self.assertEqual(response.status_code,200,response.text)
            invitation=hub.post('/api/devices/invitations').json()
            native=TestClient(app,base_url='https://hub.example')
            pair=native.post('/api/mobile/claim',json={'code':invitation['code'],'name':'HTTPS Android'}).json()
            native.headers['Authorization']='Bearer '+pair['token']
            self.assertEqual(hub.post('/api/devices/'+pair['device_id']+'/approve',json={'verification':pair['verification']}).status_code,200)
            item=hub.post('/api/todos',json={'title':'每天打卡','repeat':'daily','due_at':'2026-12-08T18:00'}).json()
            change=native.get('/api/mobile/todos/changes').json()['changes'][-1]
            op=self.operation('complete',item['id'],change['revision'])
            response=native.post('/api/mobile/todos/operations',json=op)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(native.post('/api/mobile/todos/operations',json=op).json(),response.json())
            self.assertEqual(len(hub.get('/api/todos?status=all').json()),2)
            self.assertEqual(native.get('/api/mobile/todos/changes').headers['cache-control'],'no-store')
            native.close();hub.close()


if __name__ == '__main__': unittest.main()

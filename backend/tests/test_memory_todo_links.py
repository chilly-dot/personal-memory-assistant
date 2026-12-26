"""All records and accounts are synthetic. No network/model services."""
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient
from backend.main import app
from backend.tests import test_mobile_workspace as fixture
from backend.persistence.core_store import CoreStore
from backend.runtime_paths import account_scope
from backend.todos import todo_store


class LinkTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown, self)
        self.mem = self.memory('合成文档')
        self.key = self.mem['id']
        self.body = dict(title='提交资料', memory_id=self.key, request_id=uuid4().hex)
        self.base = '/api/todos/'
        self.reverse = self.base + 'by-memory/' + self.key

    def memory(self, title):
        response = self.pc.post('/api/memory/entry', json=dict(title=title, text=title+'专用测试内容'))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def create(self):
        response = self.pc.post(self.base+'from-memory', json=self.body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_concurrent_replay_and_distinct_request(self):
        with ThreadPoolExecutor(3) as pool:
            ids = list(pool.map(lambda _: self.create()['id'], range(3)))
        self.assertEqual(len(set(ids)), 1)
        for change in (dict(title='改名'), dict(memory_id=self.memory('其他内容')['id']), dict(request_id=uuid4().hex)):
            self.assertEqual(self.pc.post(self.base+'from-memory', json={**self.body, **change}).status_code, 409)
        self.assertEqual(len(self.pc.get(self.reverse).json()), 1)

    def test_update_delete_restore_does_not_touch_original(self):
        item = self.create()
        self.assertFalse(item['memory_id'])
        with account_scope(self.account):
            from backend.todo_sync import pull
            self.assertNotIn('reference_memory_ids', pull(todo_store)['changes'][-1]['todo'])
        self.assertEqual((item['notes'], item['attachments']), ('', []))
        url = self.base + item['id']
        self.pc.patch(url, json=dict(title='新名称', reference_memory_ids=[])).raise_for_status()
        self.assertEqual(self.pc.get(self.reverse).json()[0]['title'], '新名称')
        self.assertEqual(self.pc.post(url+'/complete?expected_revision=1').status_code, 409)
        self.pc.post(url+'/complete?expected_revision=2').raise_for_status()
        self.assertEqual(self.pc.get(self.base+'memory-progress').json()[self.key], dict(total=1, completed=1))
        record = self.pc.delete(url).json()['recycle_id']
        self.assertEqual(self.pc.get(self.reverse).json(), [])
        self.pc.post('/api/recycle-bin/'+record+'/restore').raise_for_status()
        source = self.pc.get(url+'/memories').json()['sources'][0]
        self.assertEqual(source['memory'], self.mem)
        with account_scope(self.account):
            backup = json.loads(CoreStore().export_bytes('todos'))
            self.assertEqual(backup[0]['reference_memory_ids'], [self.key])

    def test_link_unlink_conflicts_and_recurrence(self):
        task = self.pc.post('/api/todos',json=dict(title='复习',repeat='daily',due_at='2030-01-01T10:00')).json()
        url = self.base + task['id']
        req = dict(action='link',memory_id=self.key,expected_revision=1)
        for _ in range(2):
            self.assertEqual(self.pc.post(url+'/memories',json=req).json()['revision'], 2)
        req['action'] = 'unlink'
        self.assertEqual(self.pc.post(url+'/memories',json=req).status_code,409)
        following = self.pc.post(url+'/complete').json()['next']
        self.assertEqual(following['reference_memory_ids'], [self.key])
        self.assertEqual(len(self.pc.get(self.reverse).json()), 2)
        self.pc.post(url+'/memories',json={**req,'expected_revision':3}).raise_for_status()
        self.assertEqual(len(self.pc.get(self.reverse).json()), 1)

    def test_source_removal_restore_and_account_boundary(self):
        task = self.create()
        url = self.base+task['id']+'/memories'
        with TestClient(app) as other:
            other.post('/api/auth/register',json=dict(username='OtherSynthetic',password='synthetic-pass')).raise_for_status()
            for path in (self.reverse, url):
                self.assertEqual(other.get(path).status_code, 404)
            self.assertEqual(other.post(self.base+'from-memory',json=self.body).status_code,404)
            self.assertEqual(other.get(self.base+'memory-progress').json(), {})
            self.assertEqual(other.get(self.base+'link-options/memory').json(), [])
        self.pc.post('/api/auth/login', json=dict(username='SyntheticWorkspace', password='synthetic-password')).raise_for_status()
        removed = self.pc.delete('/api/memory/semantic/long/'+self.key).json()
        self.assertIsNone(self.pc.get(url).json()['sources'][0]['memory'])
        self.pc.post('/api/recycle-bin/'+removed['recycle_id']+'/restore').raise_for_status()
        self.assertEqual(self.pc.get(url).json()['sources'][0]['memory']['id'],self.key)
        self.assertEqual(self.pc.get(self.base+'link-options/todo?q=提交').json()[0]['id'],task['id'])

    def test_unrelated_legacy_task_keeps_revision_and_sync_cursor(self):
        with account_scope(self.account):
            from backend.todo_sync import pull
            from backend.todos import TodoInput
            existing = todo_store.create(TodoInput(title='保留原任务'))
            cursor = pull(todo_store)['cursor']
        created = self.create()
        with account_scope(self.account):
            self.assertEqual(todo_store.get(existing.id).revision, existing.revision)
            self.assertEqual([r['id'] for r in pull(todo_store, cursor)['changes']], [created['id']])

    def test_alias_and_mirror(self):
        target = self.memory('合并目标')
        task = self.create()
        with account_scope(self.account):
            store = CoreStore()
            rows = store.read('semantic.long')
            next(r for r in rows if r['id']==self.key)['metadata']['merged_into'] = target['id']
            store.replace('semantic.long',rows)
            todo_store.link_memory(task['id'],target['id'])
        progress = self.pc.get(self.base+'memory-progress').json()
        self.assertEqual(progress, {target['id']:dict(total=1,completed=0)})
        self.assertTrue(self.pc.get(self.reverse).json()[0]['mirror'])
        res = self.pc.post(self.base+task['id']+'/memories',
                           json=dict(action='unlink',memory_id=target['id'],expected_revision=2))
        self.assertEqual(res.status_code,409)

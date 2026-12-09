"""Strict auth tests use synthetic accounts in a fresh temporary data root."""
import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.persistence.core_store import CoreStore
from backend.main import app
from backend import accounts
from backend.runtime_paths import account_scope, DATA_DIR
from backend.memory import semantic_memory, working_memory, summarizer
from backend.memory.working import WorkingMemory
from backend.memory.schema import MemoryItem
from backend.config import config
from backend.api import backup


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patches = [patch('backend.runtime_paths.ROOT_DATA_DIR', self.root),
                        patch('backend.accounts.ROOT_DATA_DIR', self.root),
                        patch.object(app.state, 'allow_legacy_test_access', False)]
        for p in self.patches: p.start()
        self.client = TestClient(app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        for p in reversed(self.patches): p.stop()
        self.temp.cleanup()

    def register(self, name='Alice', password='alice-password'):
        r = self.client.post('/api/auth/register', json={'username':name, 'password':password})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()['account']['id']

    def login(self, name='Alice', password='alice-password'):
        r = self.client.post('/api/auth/login', json={'username':name, 'password':password})
        self.assertEqual(r.status_code, 200, r.text)

    def export(self, **extra):
        r = self.client.post('/api/backup/export', json={'categories':['memory','todos','resumes'], 'password':'backup-pass', **extra})
        self.assertEqual(r.status_code, 200, r.text)
        return r.content

    def restore(self, archive, **extra):
        return self.client.post('/api/backup/import', files={'file':('backup.zip',archive)}, data={'password':'backup-pass','categories':'["memory","todos","resumes"]', **extra})

    def test_unauthenticated_data_rejected_and_registration_validated(self):
        for url in ['/api/memory/entries', '/api/todos', '/api/resume/data', '/api/settings', '/api/ppt/materials', '/api/auth/accounts']:
            self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.post('/api/auth/register', json={'username':'', 'password':'123456'}).status_code, 400)
        self.assertEqual(self.client.post('/api/auth/register', json={'username':'Alice', 'password':'123'}).status_code, 400)
        self.register()
        self.assertEqual(self.client.post('/api/auth/register', json={'username':'Alice', 'password':'123456'}).status_code, 409)
        self.assertEqual(self.client.post('/api/auth/login', json={'username':'Alice', 'password':'wrong-password'}).status_code, 401)
        self.assertNotIn('alice-password', (self.root/'accounts.json').read_text())
        self.assertEqual(self.client.get('/api/todos').headers.get('cache-control'), 'no-store')

    def test_data_and_cached_services_are_isolated_legacy_is_untouched(self):
        sentinel = b'legacy-private-data'
        (self.root/'memories.semantic.long.jsonl').write_bytes(sentinel)
        alice = self.register()
        self.assertEqual(self.client.get('/api/memory/entries').json(), [])
        self.client.post('/api/memory/entry', json={'text':'Alice owns this project', 'category':'project'})
        todo = self.client.post('/api/todos', json={'title':'Alice task'}).json()
        self.client.put('/api/resume/data', json={'data':{'personalInfo':{'name':'Alice'}}})
        with account_scope(alice):
            config.update({'llm':{'api_key':'synthetic-alice-key'}})
            from backend.pptgen.pipeline import JOBS
            JOBS['shared-test-id'] = {'message':'Alice private title'}
            asyncio.run(working_memory.write(MemoryItem(memory_type='working',storage_tier='short',text='Alice chat', metadata={'role':'user'})))
            summarizer._fact_cursor = 7
        upload = self.client.post('/api/attachments/upload', files={'file':('alice.txt', b'Alice private')}).json()
        bob = self.register('Bob', 'bob-password')
        self.assertNotEqual(alice, bob)
        self.assertEqual(self.client.get('/api/memory/entries').json(), [])
        self.assertEqual(self.client.get('/api/todos').json(), [])
        self.assertEqual(self.client.get('/api/resume/data').json()['data'], {})
        self.assertEqual(self.client.get('/api/attachments/'+upload['file_id']).status_code,404)
        self.assertEqual(self.client.patch('/api/todos/'+todo['id'],json={'title':'stolen'}).status_code,404)
        self.assertEqual(self.client.put('/api/resume/data',headers={'X-PM-Account':alice},json={'data':{}}).status_code,409)
        with account_scope(bob):
            self.assertNotIn('shared-test-id', JOBS)
            self.assertEqual(config.get_llm_cfg()['api_key'],'')
            self.assertEqual(working_memory._items,[])
            self.assertEqual(summarizer._fact_cursor,0)
        self.login()
        self.assertEqual(len(self.client.get('/api/memory/entries').json()),1)
        self.assertEqual(self.client.get('/api/todos').json()[0]['title'],'Alice task')
        with account_scope(alice):
            self.assertEqual(WorkingMemory()._items[0].text,'Alice chat')
        self.assertEqual((self.root/'memories.semantic.long.jsonl').read_bytes(),sentinel)

    def test_remembered_login_logout_and_task_guard(self):
        identity = self.register()
        token = self.client.cookies.get(accounts.COOKIE)
        self.client.cookies.clear()
        session = self.client.get('/api/auth/session')
        self.assertTrue(session.json()['authenticated'])
        self.assertEqual(self.client.cookies.get(accounts.COOKIE),token)
        with accounts.busy('PPT generation',identity):
            self.assertEqual(self.client.post('/api/auth/logout').status_code,409)
            self.assertEqual(self.client.post('/api/auth/register',json={'username':'Bob','password':'bob-password'}).status_code,409)
        self.assertEqual(self.client.post('/api/auth/logout').status_code,200)
        self.assertFalse(self.client.get('/api/auth/session').json()['authenticated'])
        self.assertEqual(self.client.get('/api/todos').status_code,401)

    def test_backup_matching_new_registration_maps_new_id_and_checks_before_write(self):
        old_id = self.register()
        self.client.post('/api/todos',json={'title':'portable task'})
        archive = self.export()
        # Simulate another device with independently salted registrations.
        self.client.cookies.clear()
        accounts._write('accounts.json', {'accounts':[]})
        accounts._write('local-session.json',{})
        wrong_id = self.register(password='different-password')
        r = self.restore(archive)
        self.assertEqual(r.status_code,403,r.text)
        self.assertFalse((self.root/'profiles'/wrong_id/'todos.json').exists())
        accounts._write('accounts.json', {'accounts':[]})
        accounts._write('local-session.json',{})
        self.client.cookies.clear()
        new_id = self.register()
        self.assertNotEqual(new_id,old_id)
        self.assertEqual(self.restore(archive).status_code,200)
        self.assertEqual(self.client.get('/api/todos').json()[0]['title'],'portable task')

    def test_multi_account_export_and_restore_all_credentials_validated_first(self):
        alice = self.register()
        self.client.post('/api/todos',json={'title':'Alice task'})
        bob = self.register('Bob','bob-password')
        self.client.post('/api/todos',json={'title':'Bob task'})
        self.login()
        r = self.client.post('/api/backup/export',json={'categories':['todos'],'password':'backup-pass','account_ids':[alice,bob]})
        self.assertEqual(r.status_code,403)
        archive = self.export(account_ids=[alice,bob],account_passwords={bob:'bob-password'})
        with account_scope(alice):
            CoreStore().replace('todos', [])
        with account_scope(bob):
            CoreStore().replace('todos', [])
        wrong = self.restore(archive,account_ids=json.dumps([alice,bob]),account_passwords=json.dumps({bob:'wrong'}))
        self.assertEqual(wrong.status_code,403)
        self.assertEqual(self.client.get('/api/todos').json(),[])
        good = self.restore(archive,account_ids=json.dumps([alice,bob]),account_passwords=json.dumps({bob:'bob-password'}))
        self.assertEqual(good.status_code,200,good.text)
        self.assertEqual(good.json()['imported']['accounts'],2)
        self.assertEqual(self.client.get('/api/todos').json()[0]['title'],'Alice task')
        self.login('Bob','bob-password')
        self.assertEqual(self.client.get('/api/todos').json()[0]['title'],'Bob task')

    def test_compatible_backup_hides_credential_hashes_and_legacy_restore_is_rejected(self):
        import zipfile
        self.register()
        archive = self.export(archive_format='compatible')
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            self.assertIn('protected-account.zip',z.namelist())
            self.assertFalse(any(i.flag_bits & 1 for i in z.infolist()))
            self.assertNotIn(b'backup_verifier', z.read('manifest.json'))
        self.assertEqual(self.restore(archive).status_code,200)
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            z.writestr('manifest.json','{"categories":["todos"]}')
            z.writestr('todos/todos.json','[]')
        self.assertEqual(self.restore(buf.getvalue()).status_code,403)

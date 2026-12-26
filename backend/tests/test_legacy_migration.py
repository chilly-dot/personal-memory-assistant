"""Legacy migration must preserve source data and avoid model calls."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock

import numpy as np
from fastapi.testclient import TestClient
from backend.persistence.core_store import CoreStore
from backend.main import app
from backend import accounts
from backend.memory.schema import MemoryItem
from backend.todos import TodoItem
from backend.runtime_paths import account_scope, DATA_DIR


from backend.tests.plugin_fixtures import installed_features
setUpModule = installed_features('career', 'ppt')


class LegacyMigrationTests(unittest.TestCase):
    def test_equivalent_root_paths_keep_containment_checks(self):
        from backend.api.legacy import _regular
        from fastapi import HTTPException
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root/'child').mkdir()
            inside = root/'sample.txt'; inside.write_text('synthetic')
            alias = root/'child'/'..'
            self.assertTrue(_regular(inside, alias))
            with self.assertRaises(HTTPException):
                _regular(inside, root/'child')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)/'data'
        self.root.mkdir()
        self.source = Path(self.temp.name)/'old-data'
        self.source.mkdir()
        self.patches = [patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),
            patch('backend.accounts.ROOT_DATA_DIR',self.root), patch('backend.api.legacy.ROOT_DATA_DIR',self.root),
            patch.dict(os.environ,{'LOCALAPPDATA':str(Path(self.temp.name)/'local')}),
            patch.object(app.state,'allow_legacy_test_access',False),
            patch('backend.llm.client.llm_client.embed',new_callable=AsyncMock,return_value=(None,0))]
        for p in self.patches: p.start()
        self.client = TestClient(app)
        self.client.__enter__()
        self.identity = self.client.post('/api/auth/register',json={'username':'Migration User','password':'test-password'}).json()['account']['id']

    def tearDown(self):
        self.client.__exit__(None,None,None)
        for p in reversed(self.patches): p.stop()
        self.temp.cleanup()

    def write(self,rel,data):
        path = self.source/rel
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode())

    def preview(self):
        r = self.client.post('/api/backup/legacy/preview',json={'source':str(self.source)})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def migrate(self, **extra):
        data = {'source':str(self.source),'source_token':self.preview()['source_token'],
                'target_account_id':self.identity,'password':'test-password',
                'categories':['memory','todos','resumes','presentations','llm_key','embedding'],**extra}
        return self.client.post('/api/backup/legacy/import',json=data)

    def contents(self,root):
        return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob('*') if p.is_file()}

    def seed(self):
        item = MemoryItem(text='Legacy project evidence',category='project',memory_type='semantic',storage_tier='long',vector_id=0)
        self.write('memories.semantic.long.jsonl',(item.model_dump_json()+'\n').encode())
        np.save(self.source/'vectors.npy',np.array([[.1,.2]],dtype=np.float32))
        self.write('index.json',{'count':1,'dimension':2,'model':'synthetic','ids':[item.id]})
        todo = TodoItem(title='Legacy todo')
        self.write('todos.json',[todo.model_dump(mode='json')])
        self.write('resumes/r-old.json',{'name':'Old resume','state':{'personalInfo':{'name':'Old applicant'}}})
        self.write('resume_data.json',{'personalInfo':{'name':'Older applicant'}})
        self.write('resume_templates/test/template.json',{'name':'Test template'})
        self.write('attachments/original.txt',b'Original attachment')
        self.write('presentations/deck-old/meta.json',{'title':'Old paper deck'})
        self.write('presentations/deck-old/deck.pptx',b'Synthetic PPT')
        self.write('presentations/_uploads/0123456789ab/meta.json',{'papers':[]})
        self.write('presentations/_uploads/0123456789ab/paper.pdf',b'Synthetic PDF')
        self.write('settings.json',{'llm':{'api_key':'synthetic-key'},'embedding':{'api_key':'synthetic-embedding'},'memory':{'short_capacity':30}})
        return item,todo

    def test_full_migration_preserves_original_vectors_and_is_repeatable(self):
        item,_ = self.seed()
        original = self.contents(self.source)
        original_read = Path.read_bytes
        def bounded_read(path):
            if path.suffix in {'.txt','.pdf','.pptx'}:
                raise AssertionError('Large attachment read into memory: '+str(path))
            return original_read(path)
        with patch.object(Path,'read_bytes',bounded_read):
            result = self.migrate()
        self.assertEqual(result.status_code,200,result.text)
        payload = result.json()
        self.assertTrue(payload['source_retained'])
        self.assertTrue(Path(payload['safety_backup']).is_file())
        safety = self.client.post('/api/backup/preview',files={'file':('safety.zip',Path(payload['safety_backup']).read_bytes())},data={'password':'test-password'})
        self.assertEqual(safety.status_code,200,safety.text)
        self.assertEqual(self.contents(self.source),original)
        with account_scope(self.identity):
            from backend.persistence.vector_store import vector_store
            self.assertEqual(vector_store.export_cache()[0], (self.source/'vectors.npy').read_bytes())
            self.assertEqual(CoreStore().read('semantic.long')[0]['vector_id'],0)
            self.assertTrue((DATA_DIR/'presentations/_uploads/0123456789ab/paper.pdf').exists())
            self.assertEqual(json.loads((DATA_DIR/'settings.json').read_text(encoding='utf-8'))['memory']['short_capacity'],30)
            before = len(list((DATA_DIR/'resumes').glob('*.json')))
        again = self.migrate()
        self.assertEqual(again.status_code,200,again.text)
        with account_scope(self.identity):
            self.assertEqual(len(list((DATA_DIR/'resumes').glob('*.json'))),before)
        self.assertEqual(len(self.client.get('/api/memory/entries').json()),1)
        from backend.llm.client import llm_client
        llm_client.embed.assert_not_called()

    def test_selective_merge_keeps_current_data_and_other_accounts_isolated(self):
        item,todo = self.seed()
        self.client.post('/api/todos',json={'title':'Current todo'})
        self.client.post('/api/memory/entry',json={'text':'Current memory','category':'project'})
        with patch('backend.plugins.states', return_value={}):
            result = self.migrate(categories=['memory','todos'])
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(len(self.client.get('/api/todos').json()),2)
        with account_scope(self.identity):
            incoming = CoreStore().read('semantic.long')
            self.assertIsNone(next(value for value in incoming if value['id']==item.id)['vector_id'])
            self.assertFalse((DATA_DIR/'presentations').exists())
            self.assertNotIn('synthetic-key',(DATA_DIR/'settings.json').read_text(encoding='utf-8'))
        self.client.post('/api/auth/register',json={'username':'Other User','password':'other-password'})
        self.assertEqual(self.client.get('/api/todos').json(),[])
        self.assertEqual(self.client.get('/api/memory/entries').json(),[])
        self.assertEqual(self.client.post('/api/backup/legacy/preview',json={'source':str(self.source)}).status_code,403)

    def test_wrong_credentials_stale_source_and_profile_paths_rejected_before_writes(self):
        self.seed()
        profile = self.root/'profiles'/self.identity
        original = self.contents(profile) if profile.exists() else {}
        self.assertEqual(self.migrate(password='wrong-password').status_code,403)
        self.assertEqual(self.migrate(target_account_id='wrong-id').status_code,403)
        token = self.preview()['source_token']
        self.write('todos.json',[])
        self.assertEqual(self.migrate(source_token=token).status_code,409)
        profile.mkdir(parents=True,exist_ok=True)
        self.assertEqual(self.client.post('/api/backup/legacy/preview',json={'source':str(profile)}).status_code,400)
        self.assertEqual(self.contents(profile),original)

    def test_corrupt_files_and_attachment_conflicts_abort_and_busy_scope_blocks_writes(self):
        self.seed()
        self.write('resumes/r-old.json',b'{invalid-json')
        result = self.migrate()
        self.assertEqual(result.status_code,400,result.text)
        with account_scope(self.identity):
            self.assertFalse((DATA_DIR/'todos.json').exists())
            self.assertFalse((DATA_DIR/'backups').exists())
            p = DATA_DIR/'attachments/original.txt'
            p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(b'Current attachment')
        self.write('resumes/r-old.json',{'name':'valid','state':{}})
        self.assertEqual(self.migrate().status_code,409)
        with account_scope(self.identity), accounts.busy('旧版数据迁移'):
            self.assertEqual(self.client.post('/api/todos',json={'title':'Busy write'}).status_code,409)
            self.assertEqual(p.read_bytes(),b'Current attachment')

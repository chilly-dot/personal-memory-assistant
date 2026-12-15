import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,AsyncMock
from fastapi.testclient import TestClient
from backend.main import app
from backend.runtime_paths import account_scope
from backend.memory import semantic_memory
from backend.memory.schema import MemoryItem
from backend.persistence.core_store import CoreStore
from backend.todos import TodoInput,TodoPatch,TodoStore,TodoConflict


class EditConflictTests(unittest.TestCase):
    def test_first_delete_after_upgrade_preserves_version_tombstone(self):
        with tempfile.TemporaryDirectory() as folder:
            store=TodoStore(Path(folder)/'todos.json');item=store.create(TodoInput(title='upgrade fixture'))
            old=item.model_dump(mode='json')
            with store.database.transaction() as db:db.execute('DROP TABLE todo_revision_counters')
            store.delete(item.id);store.database.replace('todos',[old])
            self.assertGreater(store.get(item.id).revision,item.revision)

    def test_stale_edit_rejected_and_all_writer_paths_advance_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            store=TodoStore(Path(folder)/'todos.json');item=store.create(TodoInput(title='original'))
            initial=item.revision
            changed=store.update(item.id,TodoPatch(notes='new',expected_revision=initial))
            self.assertGreater(changed.revision,initial)
            with self.assertRaises(TodoConflict):store.update(item.id,TodoPatch(title='stale',expected_revision=initial))
            self.assertEqual(store.get(item.id).title,'original')
            store.complete(item.id)
            with self.assertRaises(TodoConflict):store.update(item.id,TodoPatch(title='stale',expected_revision=changed.revision))
            latest=store.get(item.id);rows=store.database.read('todos');rows[0]['notes']='restored backup change'
            store.database.replace('todos',rows)
            self.assertGreater(store.get(item.id).revision,latest.revision)
            version=store.get(item.id).revision
            store.database.replace('todos',[])
            store.database.replace('todos',rows)
            self.assertGreater(store.get(item.id).revision,version)


class RecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patches=[patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),patch('backend.accounts.ROOT_DATA_DIR',self.root)]
        for p in self.patches:p.start()
        self.client=TestClient(app);r=self.client.post('/api/auth/register',json={'username':'RecycleAlice','password':'synthetic-pass'})
        self.assertEqual(r.status_code,200,r.text);self.identity=r.json()['account']['id']
    def tearDown(self):
        self.client.close()
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def todo(self,**values):return self.client.post('/api/todos',json={'title':'Synthetic todo',**values}).json()
    def test_api_conflict_preserves_server_and_allows_explicit_new_revision(self):
        item=self.todo();url='/api/todos/'+item['id']
        first=self.client.patch(url,json={'notes':'other window','expected_revision':item['revision']}).json()
        stale=self.client.patch(url,json={'title':'my title','expected_revision':item['revision']})
        self.assertEqual(stale.status_code,409);self.assertEqual(stale.json()['detail']['current']['notes'],'other window')
        merged=self.client.patch(url,json={'title':'my title','expected_revision':first['revision']}).json()
        self.assertEqual(merged['notes'],'other window');self.assertEqual(merged['title'],'my title')
        self.assertEqual(self.client.get('/api/todos/reminders').status_code,200)
    def test_todo_and_attachment_restore_then_permanent_purge(self):
        a=self.client.post('/api/attachments/upload',files={'file':('synthetic.txt',b'synthetic text')}).json()
        item=self.todo(attachments=[a]);url='/api/todos/'+item['id']
        removed=self.client.delete(url);self.assertEqual(removed.status_code,200,removed.text)
        recycle=removed.json()['recycle_id']
        self.assertEqual(self.client.get('/api/todos/item/'+item['id']).status_code,404)
        self.assertEqual(self.client.get('/api/attachments/'+a['file_id']).status_code,200)
        self.assertEqual(self.client.delete('/api/attachments/'+a['file_id']).status_code,409)
        self.assertEqual(self.client.post('/api/recycle-bin/'+recycle+'/restore').status_code,200)
        self.assertTrue(self.client.post('/api/recycle-bin/'+recycle+'/restore').json()['already_restored'])
        restored=self.client.get('/api/todos/item/'+item['id']).json();self.assertGreater(restored['revision'],item['revision'])
        second=self.client.delete(url).json()['recycle_id']
        self.assertEqual(self.client.delete('/api/recycle-bin/'+second).status_code,200)
        self.assertEqual(self.client.get('/api/attachments/'+a['file_id']).status_code,404)
        self.assertEqual(self.client.post('/api/recycle-bin/'+second+'/restore').status_code,409)
    def test_linked_memory_restored_without_paid_embedding(self):
        with account_scope(self.identity),patch('backend.llm.client.llm_client.embed',AsyncMock(return_value=([],0))):
            memory=asyncio.run(semantic_memory.write(MemoryItem(memory_type='semantic',storage_tier='long',text='linked synthetic')))
            from backend.todos import todo_store
            item=todo_store.create(TodoInput(title='linked'));todo_store.link_memory(item.id,memory.id)
        deleted=self.client.delete('/api/todos/'+item.id);self.assertEqual(deleted.status_code,200,deleted.text)
        with account_scope(self.identity):self.assertEqual(asyncio.run(semantic_memory.list_all()),[])
        with patch('backend.llm.client.llm_client.embed',AsyncMock(side_effect=AssertionError('must not call a model'))):
            result=self.client.post('/api/recycle-bin/'+deleted.json()['recycle_id']+'/restore')
        self.assertEqual(result.status_code,200,result.text)
        with account_scope(self.identity):self.assertEqual(asyncio.run(semantic_memory.list_all())[0].id,memory.id)
    def test_memory_delete_restore_and_cross_account_isolation(self):
        with account_scope(self.identity),patch('backend.llm.client.llm_client.embed',AsyncMock(return_value=([],0))):
            item=asyncio.run(semantic_memory.write(MemoryItem(memory_type='semantic',storage_tier='long',text='only Alice')))
        removed=self.client.delete('/api/memory/semantic/long/'+item.id);self.assertEqual(removed.status_code,200,removed.text)
        recycle=removed.json()['recycle_id']
        self.client.post('/api/auth/register',json={'username':'RecycleBob','password':'synthetic-pass'})
        self.assertEqual(self.client.get('/api/recycle-bin').json()['items'],[])
        self.assertEqual(self.client.post('/api/recycle-bin/'+recycle+'/restore').status_code,404)
        self.client.post('/api/auth/login',json={'username':'RecycleAlice','password':'synthetic-pass'})
        self.assertEqual(self.client.post('/api/recycle-bin/'+recycle+'/restore').status_code,200)
    def test_delete_rollback_retains_cache_and_database(self):
        item=self.todo()
        from backend import recycle_bin
        with patch('backend.todos.TodoStore.delete',side_effect=OSError('synthetic full disk')):
            response=self.client.delete('/api/todos/'+item['id'])
        self.assertEqual(response.status_code,500)
        self.assertEqual(self.client.get('/api/todos/item/'+item['id']).status_code,200)
        self.assertEqual(self.client.get('/api/recycle-bin').json()['items'],[])

    def test_failed_linked_delete_rolls_back_memory_vector_and_trash(self):
        with account_scope(self.identity),patch('backend.llm.client.llm_client.embed',AsyncMock(return_value=([1.,0.],2))):
            memory=asyncio.run(semantic_memory.write(MemoryItem(memory_type='semantic',storage_tier='long',text='vector synthetic')))
            from backend.todos import todo_store
            from backend.persistence.vector_store import vector_store
            item=todo_store.create(TodoInput(title='rollback linked'));todo_store.link_memory(item.id,memory.id)
            original=vector_store.export_cache()
        with patch('backend.todos.TodoStore.delete',side_effect=OSError('synthetic failure after memory deletion')):
            response=self.client.delete('/api/todos/'+item.id)
        self.assertEqual(response.status_code,500)
        with account_scope(self.identity):
            self.assertEqual(asyncio.run(semantic_memory.list_all())[0].id,memory.id)
            self.assertEqual(CoreStore().read('semantic.long')[0]['id'],memory.id)
            self.assertEqual(vector_store.export_cache(),original)
        self.assertEqual(self.client.get('/api/recycle-bin').json()['items'],[])

    def test_clear_and_restore_entire_memory_bundle(self):
        with account_scope(self.identity),patch('backend.llm.client.llm_client.embed',AsyncMock(return_value=([],0))):
            for i in range(3):asyncio.run(semantic_memory.write(MemoryItem(memory_type='semantic',storage_tier='long',text=f'clear synthetic {i}')))
        result=self.client.post('/api/memory/reset');self.assertEqual(result.status_code,200,result.text)
        identity=result.json()['recycle_id']
        self.assertEqual(self.client.get('/api/memory/entries').json(),[])
        self.assertEqual(self.client.post('/api/recycle-bin/'+identity+'/restore').status_code,200)
        self.assertEqual(len(self.client.get('/api/memory/entries').json()),3)

    def test_recycle_backup_roundtrip_and_restore_conflict_is_atomic(self):
        item=self.todo();deleted=self.client.delete('/api/todos/'+item['id']).json()['recycle_id']
        with account_scope(self.identity):
            from backend.recycle_bin import backup_rows,restore_backup
            rows=backup_rows({'todos'});self.assertEqual(len(rows),1)
            db=CoreStore();db.replace('recycle.bin',[])
            restore_backup(db,rows,{'todos'},'merge')
            # Existing id must never be overwritten by restoring the trash.
            value={**item,'title':'current replacement'};db.replace('todos',[value])
        response=self.client.post('/api/recycle-bin/'+deleted+'/restore')
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.client.get('/api/todos/item/'+item['id']).json()['title'],'current replacement')
        self.assertEqual(len(self.client.get('/api/recycle-bin').json()['items']),1)

    def test_encrypted_zip_restores_deleted_todo_and_attachment(self):
        import io,json
        from backend.api import backup
        uploaded=self.client.post('/api/attachments/upload',files={'file':('backup.txt',b'synthetic backup attachment','text/plain')}).json()
        item=self.todo(attachments=[uploaded])
        deleted=self.client.delete('/api/todos/'+item['id']).json()['recycle_id']
        output=io.BytesIO()
        with account_scope(self.identity):
            backup._write_export(backup.ExportRequest(categories=['todos'],password='synthetic-backup'),output)
        self.assertEqual(self.client.delete('/api/recycle-bin/'+deleted).status_code,200)
        self.assertEqual(self.client.get('/api/attachments/'+uploaded['file_id']).status_code,404)
        with account_scope(self.identity):
            from backend.api.attachments import ATTACH_DIR
            self.assertFalse((ATTACH_DIR/'.names'/(uploaded['file_id']+'.json')).exists())
        result=self.client.post('/api/backup/import',files={'file':('backup.zip',output.getvalue(),'application/zip')},
                                data={'password':'synthetic-backup','categories':json.dumps(['todos']),'mode':'replace'})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.client.get('/api/recycle-bin').json()['items'][0]['id'],deleted)
        self.assertEqual(self.client.post('/api/recycle-bin/'+deleted+'/restore').status_code,200)
        self.assertEqual(self.client.get('/api/todos/item/'+item['id']).json()['attachments'][0]['file_id'],uploaded['file_id'])
        self.assertEqual(self.client.get('/api/attachments/'+uploaded['file_id']).content,b'synthetic backup attachment')

    def test_purge_protects_archived_and_other_memory_tier_attachment_references(self):
        from backend.memory.schema import Attachment
        for collection,kind,tier in [('semantic.long','semantic','long'),('episodic.mid','episodic','mid'),('working.short','working','short')]:
            uploaded=self.client.post('/api/attachments/upload',files={'file':('shared.txt',b'synthetic shared content','text/plain')}).json()
            item=self.todo(attachments=[uploaded])
            with account_scope(self.identity):
                memory=MemoryItem(memory_type=kind,storage_tier=tier,text='synthetic other reference',attachments=[Attachment.model_validate(uploaded)])
                row=memory.model_dump(mode='json');row['archived']=True
                db=CoreStore();db.replace(collection,[*db.read(collection),row])
            deleted=self.client.delete('/api/todos/'+item['id']).json()['recycle_id']
            self.assertEqual(self.client.delete('/api/recycle-bin/'+deleted).status_code,200)
            self.assertEqual(self.client.get('/api/attachments/'+uploaded['file_id']).status_code,200)
            self.assertEqual(self.client.delete('/api/attachments/'+uploaded['file_id']).status_code,409)

if __name__=='__main__':unittest.main()

"""Failures spanning business objects must leave the database and live cache consistent."""
import json
import unittest
from unittest.mock import AsyncMock, patch
from fastapi import HTTPException
from backend.api import memory as api, backup
from backend.memory import categories, semantic_memory
from backend.memory.schema import MemoryItem
from backend.persistence.core_store import CoreStore
from backend.persistence.jsonl_store import JsonlStore
from backend.persistence.vector_store import vector_store
from backend.tests import test_conversation_agent as fixtures

class BusinessFailureTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.ExecutionTests.setUp
    tearDown = fixtures.ExecutionTests.tearDown

    async def seed(self):
        with patch('backend.llm.client.llm_client.embed', AsyncMock(return_value=([],0))):
            return await semantic_memory.write(MemoryItem(memory_type='semantic',storage_tier='long',category='project',text='合成事务测试资料'))

    async def test_category_delete_and_reassignment_roll_back_together(self):
        item=await self.seed()
        remove=categories.remove
        def fail_after_remove(identity):
            remove(identity)
            raise OSError('synthetic disk full')
        with patch.object(categories,'remove',side_effect=fail_after_remove):
            with self.assertRaises(OSError): await api.delete_category('project')
        self.assertEqual(categories.resolve('project'),'project')
        self.assertEqual((await semantic_memory.list_all())[0].category,'project')
        self.assertEqual(JsonlStore.read('semantic','long')[0].id,item.id)
        self.assertEqual(JsonlStore.read('semantic','long')[0].category,'project')

    async def test_failed_memory_write_does_not_remain_visible_in_live_cache(self):
        await self.seed()
        with patch.object(JsonlStore,'write_all',side_effect=OSError('synthetic disk full')), patch('backend.llm.client.llm_client.embed',AsyncMock(return_value=([],0))):
            with self.assertRaises(OSError):
                await semantic_memory.write(MemoryItem(memory_type='semantic',storage_tier='long',text='不能半完成的新记忆'))
        self.assertEqual(len(await semantic_memory.list_all()),1)
        self.assertEqual(len(JsonlStore.read('semantic','long')),1)

    async def test_invalid_todo_backup_rolls_back_selected_memories_and_categories(self):
        item=await self.seed()
        new=MemoryItem(memory_type='semantic',storage_tier='long',text='不应恢复的记忆')
        entries={'manifest.json':b'{"categories":["memory","todos"]}',
                 'memory/memories.semantic.long.jsonl':(new.model_dump_json()+'\n').encode(),
                 'todos/todos.json':json.dumps([{'title':''}]).encode()}
        with self.assertRaises(HTTPException) as ctx:
            await backup._import_entries(entries,['memory','todos'],'replace',rebuild_vectors=False)
        self.assertEqual(ctx.exception.status_code,400)
        self.assertEqual(CoreStore().read('semantic.long')[0]['id'],item.id)
        self.assertEqual((await semantic_memory.list_all())[0].id,item.id)

    async def test_malformed_jsonl_backup_never_silently_drops_rows(self):
        item=await self.seed()
        entries={'manifest.json':b'{"categories":["memory"]}', 'memory/memories.semantic.long.jsonl':b'{bad-json'}
        with self.assertRaises(HTTPException): await backup._import_entries(entries,['memory'],'replace')
        self.assertEqual(JsonlStore.read('semantic','long')[0].id,item.id)

    async def test_vector_pair_and_live_cache_roll_back_on_failed_write(self):
        await self.seed()
        vector_store.add('first',[1.,0.],dimension=2)
        before=vector_store.export_cache()
        with patch.object(CoreStore,'transaction',side_effect=OSError('synthetic full disk')):
            with self.assertRaises(OSError): vector_store.add('second',[0.,1.],dimension=2)
        self.assertEqual(vector_store.export_cache(),before)
        vector_store._load()
        self.assertEqual(vector_store.export_cache(),before)

    async def test_stream_upload_cannot_be_downloaded_while_incomplete(self):
        from backend.api import attachments
        from types import SimpleNamespace
        file_id='b'*16
        from backend.runtime_paths import DATA_DIR
        target=DATA_DIR/'attachments'/(file_id+'_stream.txt')
        target.parent.mkdir(parents=True,exist_ok=True)
        reads=0
        async def read(size):
            nonlocal reads
            reads+=1
            if reads==1: return b'synthetic-content'
            self.assertIsNone(attachments.find_file(file_id))
            return b''
        upload=SimpleNamespace(filename='stream.txt',content_type='text/plain',read=read)
        with patch.object(attachments,'ATTACH_DIR',target.parent), patch.object(attachments,'_upload_target',return_value=(file_id,target,'stream.txt')):
            result=await attachments.save_upload_stream(upload)
            self.assertEqual(attachments.find_file(file_id),target)
        self.assertEqual(result['size'],len(b'synthetic-content'))

    async def test_legacy_matrix_without_index_falls_back_to_original_memories(self):
        import numpy as np
        from backend.persistence.vector_store import VECTORS_PATH
        await self.seed()
        np.save(VECTORS_PATH, np.array([[1.,0.]],dtype=np.float32))
        vector_store._load()
        self.assertEqual(vector_store.search([1.,0.]),[])
        self.assertEqual(len(await semantic_memory.list_all()),1)

    async def test_corrupt_derived_cache_does_not_hide_original_memories(self):
        await self.seed()
        with CoreStore().transaction() as db:
            db.execute("INSERT INTO artifacts VALUES ('vectors',?,?)",(b'broken-npy',json.dumps({'ids':['x'],'dimension':2})))
        vector_store._load()
        self.assertEqual(vector_store.search([1.,0.]),[])
        self.assertEqual(len(await semantic_memory.list_all()),1)

"""Category migration, account boundaries, atomic reassignment and actual agent consent flow."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from backend import conversation_agent as agent, job_agent as jobs
from backend.api import memory as api, conversation_agent as agent_api, backup
from backend.memory import categories, semantic_memory
from backend.memory.knowledge import add_source, remember
from backend.memory.retriever import recall_semantic
from backend.memory.schema import MemoryItem
from backend.runtime_paths import account_scope
from backend.tests import test_conversation_agent as fixtures
from backend.tests.test_conversation_agent import task, decision


class CategoryTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.ExecutionTests.setUp
    tearDown = fixtures.ExecutionTests.tearDown
    run_outputs = fixtures.ExecutionTests.run_outputs
    async def seed(self, category='project', text='这是用户提供的真实项目记录'):
        with patch.object(agent.llm_client, 'embed', AsyncMock(return_value=([], 0))):
            return await semantic_memory.write(MemoryItem(memory_type='semantic', storage_tier='long',
                category=category, text=text, metadata={'title':text[:12]}, attachments=[]))

    async def test_initial_catalogue_and_stable_legacy_ids(self):
        rows = categories.catalogue()
        self.assertEqual(len(rows), 7)
        self.assertEqual(categories.resolve('项目经历'), 'project')
        self.assertEqual(rows[-1]['name'], '未分类')
        item = await self.seed()
        categories.rename('project', '研究项目')
        self.assertEqual((await semantic_memory.list_all())[0].id, item.id)
        self.assertEqual((await semantic_memory.list_all())[0].category, 'project')
        self.assertEqual(categories.resolve('研究项目'), 'project')

    async def test_crud_trim_duplicate_reserved_and_blank(self):
        row = categories.create('  科研笔记  ')
        self.assertEqual(row['name'], '科研笔记')
        for label in ('科研笔记', ' 科研笔记 ', '全部', '未分类', 'other', 'ALL', '', '   ', 'a\nb', 'x'*51):
            with self.assertRaises(ValueError, msg=repr(label)):
                categories.create(label)
        categories.rename(row['id'], '阅读记录')
        with self.assertRaises(ValueError): categories.rename(row['id'], '项目经历')
        with self.assertRaises(ValueError): categories.rename('other', '资料')
        with self.assertRaises(ValueError): categories.remove('other')
        categories.remove(row['id'])
        self.assertIsNone(categories.resolve('阅读记录'))

    async def test_account_catalogue_isolation_and_reload(self):
        row = categories.create('账号甲专属')
        with account_scope('category-account-b'):
            self.assertIsNone(categories.resolve(row['id']))
            categories.create('账号乙专属')
        self.assertIsNone(categories.resolve('账号乙专属'))
        self.assertEqual(categories.resolve('账号甲专属'), row['id'])
        from backend.persistence.core_store import CoreStore
        self.assertIn('账号甲专属', CoreStore().export_bytes('categories').decode())

    async def test_manual_create_and_edit_custom_category_validation(self):
        row = categories.create('论文阅读')
        with patch.object(agent.llm_client,'embed',AsyncMock(return_value=([],0))):
            item = await api.create_entry(api.EntryRequest(category=row['id'], text='论文方法摘要'))
            edited = await api.update_entry(item['id'], api.EntryPatch(category='info'))
        self.assertEqual(item['category'], row['id'])
        self.assertEqual(edited['category'], 'info')
        for value in ('missing', 'all'):
            with self.assertRaises(HTTPException):
                await api.create_entry(api.EntryRequest(category=value, text='不能凭空创建分类'))
            with self.assertRaises(HTTPException):
                await api.update_entry(item['id'], api.EntryPatch(category=value))

    async def test_delete_rehomes_all_memories_including_archived_without_embedding(self):
        first = await self.seed()
        second = await self.seed(text='第二条记录')
        second.metadata['merged_into'] = first.id
        second.vector_id = 12
        before = second.model_dump()
        with patch.object(agent.llm_client,'embed',AsyncMock()) as embed:
            result = await api.delete_category('project')
            embed.assert_not_awaited()
        self.assertEqual(result['moved'], 2)
        rows = await semantic_memory.list_all(include_archived=True)
        self.assertEqual([r.category for r in rows], ['other', 'other'])
        archived = next(r for r in rows if r.id == second.id)
        self.assertEqual(archived.vector_id, 12)
        self.assertEqual(archived.text, before['text'])
        self.assertTrue(archived.metadata['history'])
        self.assertIsNone(categories.resolve('project'))
        categories.catalogue()
        self.assertIsNone(categories.resolve('project'))

    async def test_bulk_all_or_nothing_and_disk_failure(self):
        first, second = await self.seed(), await self.seed(text='第二条项目')
        row = categories.create('归档资料')
        with self.assertRaises(HTTPException):
            await api.reclassify_entries(api.CategoryBatch(item_ids=[first.id,'missing'], category=row['id']))
        self.assertEqual(first.category, 'project')
        with patch('backend.persistence.jsonl_store.JsonlStore.write_all', side_effect=OSError('synthetic disk full')):
            with self.assertRaises(OSError):
                await semantic_memory.reclassify([first.id], row['id'])
        self.assertEqual((await semantic_memory.list_all())[0].category, 'project')
        with patch.object(agent.llm_client,'embed',AsyncMock()) as embed:
            result=await api.reclassify_entries(api.CategoryBatch(item_ids=[first.id,second.id,first.id],category=row['id']))
            embed.assert_not_awaited()
        self.assertEqual(result['updated'],2)
        self.assertEqual(len(await api.list_entries(category=row['id'])), 2)
        self.assertEqual((await api.memory_stats())['by_category'][row['id']],2)

    async def test_deleted_default_never_reappears_from_automatic_write_or_upsert(self):
        await api.delete_category('info')
        item = await self.seed(category='info')
        self.assertEqual(item.category,'other')
        with patch.object(agent.llm_client,'embed',AsyncMock(return_value=([],0))):
            item = await semantic_memory.upsert_by_key('姓名','合成用户',category='info')
            item = await semantic_memory.upsert_by_key('姓名','合成用户更新',category='info')
        self.assertEqual(item.category,'other')
        self.assertIsNone(categories.resolve('info'))

    async def test_inflight_write_cannot_resurrect_deleted_category(self):
        started, released = asyncio.Event(), asyncio.Event()
        async def embed(text):
            started.set(); await released.wait(); return [],0
        with patch.object(agent.llm_client,'embed',embed):
            runner=asyncio.create_task(semantic_memory.write(MemoryItem(memory_type='semantic',storage_tier='long',text='并发保存',category='project')))
            await started.wait()
            await api.delete_category('project')
            released.set(); item=await runner
        self.assertEqual(item.category,'other')

    async def test_agent_new_category_waits_then_approval_creates_and_saves(self):
        row,_=await self.run_outputs(task('automatic'),[decision('write_memory',{'text':'用户科研学习记录','title':'学习','category':'科研学习','category_reason':'与现有分类均不匹配'})])
        self.assertEqual(row['status'],'waiting_approval')
        self.assertIsNone(categories.resolve('科研学习'))
        self.assertEqual(await semantic_memory.list_all(),[])
        pending=row['pending']; self.assertEqual(pending['category_proposal']['name'],'科研学习')
        with patch.object(agent.llm_client,'embed',AsyncMock(return_value=([],0))):
            row['status']='running'
            row,_=await self.run_outputs(row,[decision('finish',message='已保存科研学习记忆')],pending)
        self.assertEqual(row['status'],'completed')
        self.assertEqual((await semantic_memory.list_all())[0].category,categories.resolve('科研学习'))

    async def test_reject_category_continues_saving_without_creating(self):
        row,_=await self.run_outputs(task('automatic'),[decision('write_memory',{'text':'用户旅行安排记忆','category':'旅行安排'})])
        with patch.object(agent_api,'launch') as launch:
            result=await agent_api.approve(row['id'],agent_api.ApprovalInput(approve=False))
        pending=launch.call_args.args[2]
        self.assertNotIn('category_proposal',pending)
        self.assertEqual(pending['arguments']['category'],'other')
        with patch.object(agent.llm_client,'embed',AsyncMock(return_value=([],0))):
            result['status']='running'
            result,_=await self.run_outputs(result,[decision('finish',message='已保存到未分类')],pending)
        self.assertEqual(result['status'],'completed')
        self.assertEqual((await semantic_memory.list_all())[0].category,'other')
        self.assertIsNone(categories.resolve('旅行安排'))

    async def test_existing_custom_category_saves_without_approval_and_is_in_model_context(self):
        row=categories.create('研究资料')
        with patch.object(agent.llm_client,'embed',AsyncMock(return_value=([],0))):
            result,model=await self.run_outputs(task('automatic'),[decision('write_memory',{'text':'用户提供的资料内容','category':'研究资料'}),decision('finish',message='保存完成')])
        self.assertEqual(result['status'],'completed')
        self.assertEqual((await semantic_memory.list_all())[0].category,row['id'])
        context=json.loads(model.call_args_list[0].args[0][1]['content'])
        self.assertIn(row['id'],[c['id'] for c in context['memory_categories']])

    async def test_grounded_automatic_memory_also_requires_category_consent(self):
        row=task('automatic'); add_source(row,'user1','我正在阅读散射理论教材',kind='user_message')
        args={'title':'教材阅读','topic':'散射理论','category':'学习记录','reason':'用户长期学习内容','confidence':1,
              'evidence':[{'source_id':'user1','quote':'我正在阅读散射理论教材'}]}
        row,_=await self.run_outputs(row,[decision('remember_fact',args)])
        self.assertEqual(row['status'],'waiting_approval')
        with self.assertRaises(ValueError): await remember(row,args)
        self.assertIsNone(categories.resolve('学习记录'))
        pending=row['pending'];row['status']='running'
        with patch.object(agent.llm_client,'embed',AsyncMock(return_value=([],0))):
            row,_=await self.run_outputs(row,[decision('finish',message='保存完成')],pending)
        self.assertEqual(row['status'],'completed')
        self.assertEqual((await semantic_memory.list_all())[0].category,categories.resolve('学习记录'))

    async def test_plain_category_enumeration_retrieves_custom_and_renamed_categories(self):
        row=categories.create('科研笔记')
        for i in range(4): await self.seed(row['id'],f'实验记录{i}：数据正在核验')
        with patch.object(agent.llm_client,'embed',AsyncMock(return_value=([],0))):
            results=await recall_semantic(semantic_memory,'列出所有科研笔记',top_k=1,complete_categories=True)
        self.assertEqual(len(results),4)
        await api.rename_category(row['id'],api.CategoryName(name='实验日志'))
        with patch.object(agent.llm_client,'embed',AsyncMock(return_value=([],0))):
            results=await recall_semantic(semantic_memory,'列出所有实验日志',top_k=1,complete_categories=True)
        self.assertEqual(len(results),4)

    async def test_backup_roundtrip_restores_names_empty_categories_and_assignments(self):
        row=categories.create('空分类')
        categories.rename('project','研究经历')
        item=await self.seed()
        entries=dict(backup._memory_backup_entries()[0])
        entries={k:v.read_bytes() if hasattr(v,'read_bytes') else v for k,v in entries.items()}
        entries['manifest.json']=json.dumps({'categories':['memory']}).encode()
        categories.remove(row['id']);categories.rename('project','暂时改名')
        await backup._import_entries(entries,['memory'],'replace',rebuild_vectors=False)
        self.assertEqual(categories.resolve('空分类'),row['id'])
        self.assertEqual(categories.resolve('研究经历'),'project')
        self.assertEqual((await semantic_memory.list_all())[0].id,item.id)

    async def test_backup_merge_same_names_remaps_new_memories(self):
        current=categories.create('同名资料')
        incoming={'version':1,'categories':[dict(id='incoming',name='同名资料',color='#7fae8d',icon='📁')]}
        item=MemoryItem(memory_type='semantic',storage_tier='long',text='备份合成内容',category='incoming')
        entries={'manifest.json':b'{"categories":["memory"]}','memory/memory-categories.json':json.dumps(incoming).encode(),
                 'memory/memories.semantic.long.jsonl':(item.model_dump_json()+'\n').encode()}
        await backup._import_entries(entries,['memory'],'merge',rebuild_vectors=False)
        self.assertEqual((await semantic_memory.list_all())[0].category,current['id'])

    async def test_invalid_category_backup_fails_before_memory_mutation(self):
        item=await self.seed()
        entries={'manifest.json':b'{"categories":["memory"]}','memory/memory-categories.json':b'{"categories":[{"id":"x","name":""}]}' }
        with self.assertRaises(HTTPException): await backup._import_entries(entries,['memory'],'replace',rebuild_vectors=False)
        self.assertEqual((await semantic_memory.list_all())[0].id,item.id)

    async def test_category_only_edit_preserves_vector_and_never_calls_embedding(self):
        item=await self.seed()
        item.vector_id=42
        with patch.object(agent.llm_client,'embed',AsyncMock()) as embed:
            result=await api.update_entry(item.id,api.EntryPatch(category='info'))
            embed.assert_not_awaited()
        self.assertEqual(result['category'],'info')
        self.assertEqual(result['vector_id'],42)

    async def test_stale_merged_selection_rejects_entire_batch(self):
        item=await self.seed()
        archived=await self.seed(text='已经被合并的旧条目')
        archived.metadata['merged_into']=item.id
        with self.assertRaises(HTTPException):
            await api.reclassify_entries(api.CategoryBatch(item_ids=[item.id,archived.id],category='info'))
        self.assertEqual(item.category,'project')

    async def test_concurrent_manual_create_is_reused_after_ai_approval(self):
        row,_=await self.run_outputs(task('automatic'),[decision('write_memory',{'text':'用户科研内容','category':'科研分类'})])
        created=categories.create('科研分类')
        row['status']='running'
        with patch.object(agent.llm_client,'embed',AsyncMock(return_value=([],0))):
            row,_=await self.run_outputs(row,[decision('finish',message='已保存')],row['pending'])
        self.assertEqual(row['status'],'completed')
        self.assertEqual((await semantic_memory.list_all())[0].category,created['id'])
        self.assertEqual(sum(c['name']=='科研分类' for c in categories.catalogue()),1)

    async def test_declined_name_is_not_reproposed_in_same_task(self):
        row=task('automatic');row['declined_categories']=['科研分类']
        with patch.object(agent.llm_client,'embed',AsyncMock(return_value=([],0))):
            row,_=await self.run_outputs(row,[decision('write_memory',{'text':'用户科研内容','category':'科研分类'}),decision('finish',message='已保存')])
        self.assertEqual(row['status'],'completed')
        self.assertEqual(row['observations'][0]['result']['category_name'],'未分类')
        self.assertIsNone(categories.resolve('科研分类'))

    async def test_legacy_backup_without_catalogue_adopts_unknown_category(self):
        item=MemoryItem(memory_type='semantic',storage_tier='long',text='旧备份合成资料',category='legacy_custom')
        entries={'manifest.json':b'{"categories":["memory"]}',
                 'memory/memories.semantic.long.jsonl':(item.model_dump_json()+'\n').encode()}
        await backup._import_entries(entries,['memory'],'merge',rebuild_vectors=False)
        self.assertEqual(categories.resolve('legacy_custom'),'legacy_custom')
        self.assertEqual((await semantic_memory.list_all())[0].category,'legacy_custom')

    async def test_empty_memory_merge_keeps_category_remapping_with_preserved_vectors(self):
        current=categories.create('合并资料')
        item=MemoryItem(memory_type='semantic',storage_tier='long',text='备份合成资料',category='backup_id')
        entries={'manifest.json':b'{"categories":["memory"]}',
                 'memory/memory-categories.json':json.dumps({'categories':[dict(id='backup_id',name='合并资料',color='#7fae8d')]}).encode(),
                 'memory/memories.semantic.long.jsonl':(item.model_dump_json()+'\n').encode()}
        await backup._import_entries(entries,['memory'],'merge',rebuild_vectors=False,preserve_empty_vectors=True)
        self.assertEqual((await semantic_memory.list_all())[0].category,current['id'])

    async def test_explicit_custom_name_does_not_expand_overlapping_builtin_category(self):
        from backend.memory.retriever import _detect_hints
        custom=categories.create('科研项目')
        short=categories.create('科研')
        self.assertEqual(_detect_hints('列出所有科研项目'),[custom['id']])
        self.assertEqual(set(_detect_hints('列出科研项目和科研')),{custom['id'],short['id']})
        self.assertIn('honor',_detect_hints('列出科研项目和奖项'))



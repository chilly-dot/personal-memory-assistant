"""Regression cases for measured retrieval defects and previously thin API paths."""
import asyncio
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import numpy as np
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient
from backend import conversation_agent as agent, job_agent as jobs
from backend.api import importer, memory as memory_api
from backend.api.attachments import save_upload
from backend.main import app
from backend.memory.episodic import EpisodicMemory
from backend.memory.retriever import Retriever, recall_semantic
from backend.memory.schema import MemoryItem
from backend.memory.semantic import semantic_memory
from backend.persistence.vector_store import VectorStore, vector_store
from backend.runtime_paths import account_scope
from backend.tests.test_conversation_agent import task
from backend.tests.test_react_loop import tool_response


class Isolated(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patches=[patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),
            patch.dict(os.environ,{'PM_SKILLS_DIR':str(self.root/'skills')}),
            patch.object(agent.llm_client,'embed',AsyncMock(return_value=(None,0)))]
        for p in self.patches:p.start()
        self.scope=account_scope('depth-'+uuid4().hex);self.scope.__enter__()

    def tearDown(self):
        self.scope.__exit__(None,None,None)
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()

    async def item(self,text,category='project'):
        return await semantic_memory.write(MemoryItem(memory_type='semantic',storage_tier='long',text=text,category=category))


class VectorDepthTests(Isolated):
    async def test_cosine_ranking_matches_reference_with_nonunit_vectors(self):
        rng=np.random.default_rng(512);store=VectorStore()
        store.vectors=rng.normal(size=(250,64)).astype(np.float32)
        store.index={'ids':[str(i) for i in range(250)]}
        for _ in range(8):
            q=rng.normal(size=64).astype(np.float32)
            reference=store.vectors @ q/np.linalg.norm(store.vectors,axis=1)/np.linalg.norm(q)
            found=store.search(q.tolist(),12)
            self.assertEqual([r[2] for r in found],np.argsort(-reference)[:12].tolist())
            np.testing.assert_allclose([r[1] for r in found],reference[[r[2] for r in found]],atol=1e-6)

    async def test_cached_norms_invalidated_after_append_and_reload(self):
        store=VectorStore();store.add('one',[2.,0.]);store.search([1.,0.])
        store.add('two',[0.,8.]);self.assertEqual(store.search([0.,1.])[0][0],'two')
        self.assertEqual(VectorStore().search([0.,1.])[0][0],'two')

    async def test_zero_nan_wrong_dimension_and_empty_candidates(self):
        store=VectorStore();store.add('one',[1.,0.])
        for query in ([0.,0.],[float('nan'),0.],[1.]):self.assertEqual(store.search(query),[])
        self.assertEqual(store.search([1.,0.],allowed_rows=[]),[])
        self.assertEqual(store.search([1.,0.],top_k=0),[])

    async def test_orphan_rows_do_not_displace_current_versions(self):
        store=VectorStore();store.vectors=np.asarray([[1.,0.]]*20+[[0.,1.]],dtype=np.float32)
        store.index={'ids':['edited']*20+['other']}
        items=[MemoryItem(id='edited',text='current',memory_type='semantic',storage_tier='long',vector_id=19),
               MemoryItem(id='other',text='second',memory_type='semantic',storage_tier='long',vector_id=20)]
        with patch.object(semantic_memory,'_items',items),patch('backend.memory.semantic.vector_store',store):
            self.assertEqual({x.id for x in await semantic_memory._read_vector([1.,0.],2)},{'edited','other'})

    async def test_dimension_switch_cannot_alias_old_memory(self):
        with patch.object(agent.llm_client,'embed',AsyncMock(side_effect=[([1.,0.],2),([1.,0.,0.],3)])):
            old=await self.item('old dimension');new=await self.item('new dimension')
        self.assertIsNone(old.vector_id)
        self.assertEqual([x.id for x in await semantic_memory._read_vector([1.,0.,0.],5)],[new.id])

    async def test_rebuild_keeps_original_document_identity(self):
        store=VectorStore();store.add('alpha',[1.,0.]);store.add('beta',[0.,1.])
        store.rebuild_with({1:[0.,1.]})
        self.assertEqual(store.search([0.,1.])[0],('beta',1.,0))


class RetrievalDepthTests(Isolated):
    async def test_chinese_long_question_finds_older_relevant_episode(self):
        memory=EpisodicMemory()
        for text in ['上次讨论过向量数据库迁移，需要校验维度。']+['周末午餐与天气记录。']*7:
            await memory.write(MemoryItem(memory_type='episodic',storage_tier='mid',text=text))
        found=await memory.read('我们之前讨论的向量数据库迁移有哪些注意事项？',3)
        self.assertEqual(len(found),1);self.assertIn('校验维度',found[0].text)

    async def test_episode_negative_does_not_fall_back_to_unrelated_recent_items(self):
        memory=EpisodicMemory();await memory.write(MemoryItem(memory_type='episodic',storage_tier='mid',text='项目技术方案采用Python。'))
        for query in ('火星旅行预算','我博士导师叫什么','', '之前我们说了什么'):
            with self.subTest(query=query):self.assertEqual(await memory.read(query),[])

    async def test_english_tokens_ignore_case_and_punctuation(self):
        memory=EpisodicMemory();await memory.write(MemoryItem(memory_type='episodic',storage_tier='mid',text='Discussed PostgreSQL backups.'))
        self.assertEqual(len(await memory.read('POSTGRESQL?')),1)

    async def test_sixty_honors_complete_in_both_chat_paths(self):
        for i in range(60):await self.item(f'获得合成荣誉第{i}项','honor')
        self.assertEqual(len((await Retriever().recall('列出全部荣誉'))['semantic']),60)
        result=await agent.execute(task(),'search_memory',{'query':'列出全部荣誉'})
        self.assertEqual(result['returned_count'],60);self.assertFalse(result['has_more'])

    async def test_complete_more_than_two_categories(self):
        for category in ('honor','project','work'):
            for i in range(17):await self.item(f'{category} synthetic {i}',category)
        found=await recall_semantic(semantic_memory,'列出全部荣誉、项目与实习经历',complete_categories=True)
        self.assertEqual(len(found),51)

    async def test_compressed_model_query_keeps_user_request_for_complete_list(self):
        for i in range(21):await self.item(f'合成开发经历{i}')
        row=task();row['input']['text']='请列出我的全部项目'
        result=await agent.execute(row,'search_memory',{'query':'开发经历'})
        self.assertEqual(result['returned_count'],21);self.assertEqual(result['coverage'],'scope_filtered_category')
        row=task();result=await agent.execute(row,'search_memory',{'query':'开发经历'})
        self.assertEqual(result['coverage'],'top_k_only')

    async def test_paging_and_budget_never_claim_complete(self):
        for i in range(105):await self.item(f'荣誉条目{i}','honor')
        row=task();one=await agent.execute(row,'search_memory',{'query':'所有荣誉','limit':60})
        two=await agent.execute(row,'search_memory',{'query':'所有荣誉','offset':one['next_offset'],'limit':60})
        self.assertEqual(one['total_candidates'],105);self.assertTrue(one['has_more'])
        self.assertTrue(two['source_budget_exhausted']);self.assertEqual(two['returned_count'],40)
        self.assertEqual(len(row['sources']),100)

    async def test_search_result_only_contains_current_query_page(self):
        row=task();await self.item('FastAPI接口设计');await self.item('获得数学竞赛奖','honor')
        first=await agent.execute(row,'search_memory',{'query':'FastAPI'})
        second=await agent.execute(row,'search_memory',{'query':'数学竞赛'})
        self.assertEqual(len(first['items']),1);self.assertEqual(len(second['items']),1)
        self.assertNotEqual(first['items'][0]['id'],second['items'][0]['id'])

    async def test_legacy_prompt_budget_explicitly_reports_incomplete_large_context(self):
        items=[MemoryItem(memory_type='semantic',storage_tier='long',text='长文'*3100,category='honor') for _ in range(100)]
        messages=await Retriever().build_messages('列出全部荣誉',{'semantic':items},broad=True,hinted=['honor'])
        self.assertLess(len(messages[0]['content']),64000)
        self.assertIn('本次仅提供',messages[0]['content']);self.assertIn('不可声称已完整',messages[0]['content'])

    async def test_multiple_native_calls_recover_without_executing_them(self):
        row=task();store=jobs.TaskStore();store.save(row)
        double=tool_response('create_todo',{'title':'不得执行'})
        body=double.json();body['choices'][0]['message']['tool_calls'].append(body['choices'][0]['message']['tool_calls'][0].copy())
        import httpx
        double=httpx.Response(200,request=double.request,json=body)
        transport=AsyncMock(side_effect=[double,tool_response('finish',{'message':'已修正'})])
        with patch.object(agent.llm_client,'_llm_cfg',return_value={'base_url':'https://model.invalid','api_key':'synthetic'}), \
             patch('backend.llm.client.post_model_json',transport), \
             patch('backend.llm.transport.stream_model_json',transport):
            await agent.run(store,row['id'])
        self.assertEqual(transport.await_count,2)
        final=store.get(row['id']);self.assertEqual(final['status'],'completed')
        self.assertEqual(agent.todo_store.list('all'),[]);self.assertEqual(final['calls'],2)


class ImportAndMemoryDepthTests(Isolated):
    async def test_model_iso_dates_normalize_seconds_and_timezones(self):
        from backend.todos import TodoInput
        cases={'2026-10-27':'2026-10-27','2026-10-27T14:00':'2026-10-27T14:00',
            '2026-10-27T14:00:00+08:00':'2026-10-27T14:00',
            '2026-10-27T06:00:00Z':'2026-10-27T14:00',
            '2026-10-27T23:30:00-05:00':'2026-10-28T12:30',
            '2026-10-27T06:00:30.123Z':'2026-10-27T14:00'}
        for raw,expected in cases.items():
            with self.subTest(raw=raw):self.assertEqual(TodoInput(title='ISO测试',due_at=raw).due_at,expected)
        for raw in ('2026-02-30','2026-10-27T25:00','2026-10-27T14:00+25:00','2026-10-27T14:00+08:99','9999-12-31T23:00Z'):
            with self.subTest(raw=raw),self.assertRaises(ValueError):TodoInput(title='bad',due_at=raw)

    async def test_commit_invalid_json_types_return_422_before_write(self):
        from pydantic import ValidationError
        for item in ({'text':123},{'title':[]},{'tags':'python'},{'attachments':'bad'}):
            with self.subTest(item=item),self.assertRaises(ValidationError):importer.ImportCommitRequest(items=[item])
        with self.assertRaises(ValidationError):importer.ImportCommitRequest(items=[{'text':'x'}]*201)
        self.assertEqual(await semantic_memory.list_all(),[])

    async def test_corrupt_documents_return_actionable_400(self):
        for name in ('bad.pdf','bad.docx','bad.xlsx'):
            with self.subTest(name=name),self.assertRaises(HTTPException) as caught:
                await importer.import_parse(UploadFile(filename=name,file=io.BytesIO(b'not a valid document')))
            self.assertEqual(caught.exception.status_code,400)

    async def test_chunk_long_paragraph_is_bounded_without_lost_text(self):
        text='单段文本测试'*2000
        chunks=importer._chunk(text)
        self.assertTrue(all(len(x)<=importer.CHUNK_CHARS for x in chunks));self.assertEqual(''.join(chunks),text)

    async def test_parse_draft_is_read_only_then_commit_is_idempotent(self):
        raw=json.dumps([{'text':'负责合成检索服务开发','category':'project','title':'合成测试项目'}],ensure_ascii=False)
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=raw)):
            result=await importer.import_parse(UploadFile(filename='project.txt',file=io.BytesIO('这是一份完整的合成项目资料。'.encode())))
        self.assertEqual(len(await semantic_memory.list_all()),0);self.assertEqual(len(result['drafts']),1)
        req=importer.ImportCommitRequest(items=result['drafts'])
        self.assertEqual((await importer.import_commit(req))['saved'],1)
        self.assertEqual((await importer.import_commit(req))['skipped_duplicates'],1)

    async def test_import_does_not_accept_foreign_account_attachment(self):
        with account_scope('other-'+uuid4().hex):foreign=save_upload('foreign.txt','text/plain',b'private')
        req=importer.ImportCommitRequest(items=[{'text':'first valid'},{'text':'foreign ref','attachments':[foreign]}])
        with self.assertRaises(HTTPException) as caught:await importer.import_commit(req)
        self.assertEqual(caught.exception.status_code,422);self.assertEqual(await semantic_memory.list_all(),[])

    async def test_import_rebuilds_attachment_metadata_from_own_disk(self):
        own=save_upload('safe.txt','text/plain',b'synthetic attachment')
        forged={**own,'path':'../../foreign','size':99999}
        result=await importer.import_commit(importer.ImportCommitRequest(items=[{'text':'owned file','attachments':[forged]}]))
        saved=result['items'][0]['attachments'][0]
        self.assertEqual(saved['path'],own['path']);self.assertEqual(saved['size'],own['size'])

    async def test_parse_partial_model_failure_is_explicit(self):
        with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=RuntimeError('synthetic unavailable'))):
            result=await importer.import_parse(UploadFile(filename='fixture.txt',file=io.BytesIO(b'synthetic material with enough text')))
        self.assertEqual(result['failed_chunks'],[0]);self.assertTrue(result['warnings'])

    async def test_parse_truncation_is_reported(self):
        text=('a'*2500+'\n')*32
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value='[]')):
            result=await importer.import_parse(UploadFile(filename='fixture.txt',file=io.BytesIO(text.encode())))
        self.assertTrue(result['truncated']);self.assertEqual(result['chunks'],30)

    async def test_csv_bom_and_multisheet_spreadsheet_roundtrip(self):
        self.assertIn('姓名 | 成绩',importer._extract_text_bytes('test.csv','\ufeff姓名,成绩\n甲,95'.encode()))
        from openpyxl import Workbook
        wb=Workbook();wb.active.append(['Alpha',95]);wb.create_sheet('Second').append(['Beta',88])
        buffer=io.BytesIO();wb.save(buffer);text=importer._extract_text_bytes('test.xlsx',buffer.getvalue())
        self.assertIn('Alpha | 95',text);self.assertIn('Beta | 88',text)

    async def test_blank_empty_and_oversized_uploads(self):
        for raw in (b'',b'tiny'):
            with self.subTest(length=len(raw)),self.assertRaises(HTTPException) as caught:
                await importer.import_parse(UploadFile(filename='empty.txt',file=io.BytesIO(raw)))
            self.assertEqual(caught.exception.status_code,400)
        with patch.object(importer,'MAX_PARSE_BYTES',20),self.assertRaises(HTTPException) as caught:
            await importer.import_parse(UploadFile(filename='large.txt',file=io.BytesIO(b'x'*21)))
        self.assertEqual(caught.exception.status_code,413)

    async def test_memory_manual_crud_filter_sort_and_delete(self):
        first=await memory_api.create_entry(memory_api.EntryRequest(text='后端检索项目',title='Alpha',category='project',event_time='2026-01'))
        await memory_api.create_entry(memory_api.EntryRequest(text='数学竞赛奖',title='Beta',category='honor',event_time='2025-01'))
        self.assertEqual(len(await memory_api.list_entries(category='project')),1)
        self.assertEqual(len(await memory_api.list_entries(q='Alpha')),1)
        self.assertEqual((await memory_api.list_entries(sort='event_time'))[0]['id'],first['id'])
        updated=await memory_api.update_entry(first['id'],memory_api.EntryPatch(title='Changed',tags=['python']))
        self.assertEqual(updated['metadata']['title'],'Changed')
        await memory_api.delete_item('semantic','long',first['id'])
        self.assertEqual(len(await semantic_memory.list_all()),1)

    async def test_invalid_memory_category_empty_text_and_missing_id(self):
        for req in (memory_api.EntryRequest(text=''),memory_api.EntryRequest(text='hello',category='invalid')):
            with self.assertRaises(HTTPException) as caught:await memory_api.create_entry(req)
            self.assertEqual(caught.exception.status_code,400)
        with self.assertRaises(HTTPException) as caught:await memory_api.update_entry('missing',memory_api.EntryPatch(title='x'))
        self.assertEqual(caught.exception.status_code,404)

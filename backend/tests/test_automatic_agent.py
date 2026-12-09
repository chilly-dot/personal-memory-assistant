"""Automatic ordinary work, mandatory sensitive review, built-ins and stop; no paid model."""
import asyncio
import io
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from docx import Document

from backend import agent_policy as policy, agent_documents as documents
from backend import conversation_agent as agent, job_agent as jobs, general_tools
from backend.api import conversation_agent as api
from backend.memory.schema import MemoryItem
from backend.runtime_paths import account_scope
from backend.tests import test_conversation_agent as fixtures
from backend.tests.test_conversation_agent import task, decision


class AutomaticAgentTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.ExecutionTests.setUp
    tearDown = fixtures.ExecutionTests.tearDown
    run_outputs = fixtures.ExecutionTests.run_outputs
    async def test_default_new_tasks_automatic_legacy_full_stays_reviewed(self):
        with patch.object(agent, 'launch'):
            row = await agent.create({'text': '整理资料'})
            old = await agent.create({'text': '旧请求', 'permission': 'full'})
        self.assertEqual(row['input']['permission'], 'automatic')
        self.assertEqual(old['input']['permission'], 'approval')

    async def test_create_todo_and_document_continue_without_clicks(self):
        row, _ = await self.run_outputs(task('automatic'), [
            decision('list_todos'), decision('create_todo', {'title': '明天检查资料'}),
            decision('create_document', {'title': '检查记录', 'content': '# 计划\n- 阅读资料', 'format': 'docx'}),
            decision('finish', message='待办与Word已生成')])
        self.assertEqual(row['status'], 'completed')
        self.assertIsNone(row['pending'])
        self.assertEqual(len(agent.todo_store.list('all')), 1)
        output = row['observations'][-1]['result']['outputs'][0]
        file = general_tools.workspace(row) / output['name']
        doc = Document(io.BytesIO(file.read_bytes()))
        self.assertIn('检查记录', [p.text for p in doc.paragraphs])
        self.assertIn('阅读资料', [p.text for p in doc.paragraphs])

    async def test_duplicate_automatic_todos_still_idempotent(self):
        args = {'title': '原子创建的待办'}
        row, _ = await self.run_outputs(task('automatic'), [decision('create_todo', args)] * 2 + [decision('finish', message='已创建')])
        self.assertEqual(row['status'], 'completed')
        self.assertEqual(len(agent.todo_store.list('all')), 1)

    async def test_delete_stops_before_action_and_approve_continues(self):
        item = agent.todo_store.create(agent.TodoInput(title='保留直到确认'))
        row, _ = await self.run_outputs(task('automatic'), [decision('list_todos'), decision('delete_todo', {'item_id': item.id})])
        self.assertEqual(row['status'], 'waiting_approval')
        self.assertIsNotNone(agent.todo_store.get(item.id))
        pending = row['pending']
        row['status'] = 'running'
        row, _ = await self.run_outputs(row, [decision('finish', message='已删除')], pending)
        self.assertIsNone(agent.todo_store.get(item.id))
        self.assertEqual(row['status'], 'completed')

    async def test_reject_sensitive_operation_never_executes(self):
        item = agent.todo_store.create(agent.TodoInput(title='不删除'))
        row, _ = await self.run_outputs(task('automatic'), [decision('delete_todo', {'item_id': item.id})])
        result = await api.approve(row['id'], api.ApprovalInput(approve=False))
        self.assertEqual(result['status'], 'paused')
        self.assertIsNotNone(agent.todo_store.get(item.id))

    async def test_auto_new_workspace_file_then_overwrite_requires_review(self):
        row = task('automatic')
        target = general_tools.workspace(row) / 'new.txt'
        row, _ = await self.run_outputs(row, [decision('write_file', {'path': str(target), 'content': 'first'}),
            decision('write_file', {'path': str(target), 'content': 'overwrite'})])
        self.assertEqual(row['status'], 'waiting_approval')
        self.assertEqual(target.read_text(), 'first')
        self.assertIn('diff', row['pending']['preview'])

    async def test_automatic_tools_hide_arbitrary_code_but_cannot_bypass_gate(self):
        names = {t['function']['name'] for t in agent.native_tools(task('automatic'))}
        self.assertNotIn('run_python', names)
        self.assertNotIn('run_powershell', names)
        self.assertIn('create_document', names)
        row, _ = await self.run_outputs(task('automatic'), [decision('run_python', {'code': 'raise Exception("must not run")'})])
        self.assertEqual(row['status'], 'waiting_approval')
        self.assertEqual(row['observations'], [])

    async def test_unknown_future_write_requires_review(self):
        from backend.tool_registry import ToolSpec, EmptyInput
        registry = agent.ToolRegistry()
        registry.register(ToolSpec('future_write', '新工具', EmptyInput, 'confirm', AsyncMock()))
        self.assertTrue(policy.approval_reason(registry, task('automatic'), 'future_write', {}))

    async def test_ordinary_search_only_sends_keywords_and_records_sources(self):
        search = AsyncMock(return_value={'items': [{'url': 'https://example.org/docs', 'title': '官方文档'}], 'fetched_at': 'synthetic'})
        row, _ = await self.run_with_search(search, 'python docx 官方文档')
        self.assertEqual(row['status'], 'completed')
        self.assertEqual(search.call_args.args[0], {'query': 'python docx 官方文档', 'limit': 5})
        self.assertEqual(row['web_sources']['https://example.org/docs']['title'], '官方文档')
        self.assertFalse(row['web_sources']['https://example.org/docs']['page_fetched'])

    async def run_with_search(self, search, query, row=None):
        with patch.object(general_tools, 'web_search', search):
            return await self.run_outputs(row or task('automatic'), [decision('web_search', {'query': query}), decision('finish', message='处理完成')])

    async def test_sensitive_queries_pause_before_network(self):
        for query in ('联系13812345678', 'person@example.com', 'api_key=private', '个人文档原文' * 30):
            search = AsyncMock()
            row, _ = await self.run_with_search(search, query)
            self.assertEqual(row['status'], 'waiting_approval', query)
            search.assert_not_awaited()
            self.assertTrue(row['pending']['review_reason'])

    async def test_private_document_excerpt_requires_network_review(self):
        row = task('automatic')
        private = '内部项目中第七组实验数据只有十三个样本并且未正式发表'
        row['observations'] = [{'tool': 'parse_document', 'result': {'text': private}}]
        search = AsyncMock()
        row, _ = await self.run_with_search(search, private, row)
        self.assertEqual(row['status'], 'waiting_approval')
        search.assert_not_awaited()

    async def test_private_url_query_and_embedded_research_are_reviewed(self):
        for name, args in [('read_webpage', {'url': 'https://example.org/?email=a%40example.com'}),
                           ('prepare_resume', {'research': True, 'title': '招聘13812345678'})]:
            self.assertTrue(policy.network_review(task('automatic'), name, args))

    async def test_web_failure_is_observation_then_model_can_fallback(self):
        search = AsyncMock(side_effect=ValueError('免Key搜索服务暂不可用'))
        row, _ = await self.run_with_search(search, 'PDF 标准')
        self.assertEqual(row['status'], 'completed')
        self.assertIn('暂不可用', row['observations'][0]['result']['error'])
        self.assertNotIn('web_sources', row)

    async def test_plaintext_retry_reuses_original_and_distinct_content_has_unique_name(self):
        row = task('automatic')
        args = {'title': '../../报告', 'content': 'print("data, never executed")', 'format': 'txt'}
        a = await documents.create_document(row, args)
        b = await documents.create_document(row, args)
        self.assertEqual(a['name'], b['name'])
        self.assertTrue(b['reused'])
        changed=await documents.create_document(row,{**args,'content':'a distinct new version'})
        self.assertNotEqual(a['name'],changed['name'])
        self.assertEqual(Path(a['name']).name, a['name'])
        self.assertIn('print(', (general_tools.workspace(row) / a['name']).read_text())

    async def test_history_lookup_labels_sources_and_account_isolation(self):
        from backend.memory import episodic_memory
        await episodic_memory.write(MemoryItem(text='蓝海研究项目上周已经完成实验', memory_type='episodic', storage_tier='mid'))
        args = {'query': '蓝海研究项目', 'scope': 'history', 'limit': 12}
        found = await documents.search_knowledge(task('automatic'), args)
        self.assertTrue(found['items'])
        self.assertTrue(all(i['source_label'] == '历史对话' for i in found['items']))
        with account_scope('another-synthetic-account'):
            self.assertEqual((await documents.search_knowledge(task('automatic'), args))['items'], [])

    async def test_attachment_directory_does_not_claim_parsed_text(self):
        row = task('automatic')
        row['input']['attachments'] = [{'file_id': '0123456789abcdef', 'filename': '论文.pdf'}]
        with patch.object(agent, 'execute_existing', AsyncMock(return_value={'items': []})):
            found = await documents.search_knowledge(row, {'query': '论文', 'scope': 'files', 'limit': 12})
        self.assertEqual(found['items'][0]['source_type'], 'attachment')
        self.assertNotIn('text', found['items'][0])
        self.assertIn('解析', found['coverage'])

    async def test_stop_cancels_running_tool_and_keeps_previous_outputs(self):
        row = task('automatic')
        store = jobs.TaskStore()
        entered = asyncio.Event()
        async def slow(*args):
            entered.set()
            await asyncio.sleep(30)
        with patch.object(agent.llm_client, 'chat', AsyncMock(return_value=decision('list_todos'))), patch.object(agent, 'execute', slow):
            agent.launch(store, row)
            await asyncio.wait_for(entered.wait(), timeout=2)
            stopped = await api.cancel(row['id'])
        self.assertEqual(stopped['status'], 'cancelled')
        self.assertEqual(store.get(row['id'])['status'], 'cancelled')

    async def test_automatic_ppt_prepares_and_generates_without_review(self):
        from backend.api import ppt
        with patch.object(ppt, 'make_outline', AsyncMock(return_value={'outline_id': 'synthetic', 'outline': {'title': '研究'}})), \
             patch.object(ppt, 'generate', AsyncMock(return_value={'id': 'synthetic-deck'})), \
             patch.object(ppt, 'status', AsyncMock(return_value={'done': True})):
            row = task('automatic')
            result = await agent.execute(row, 'prepare_ppt', {'title': '研究', 'query': '', 'upload_id': 'material', 'scenario': 'progress', 'page_target': 'short'})
        self.assertEqual(result['ppt_id'], 'synthetic-deck')
        self.assertIsNone(row['pending'])

    async def test_automatic_resume_only_selects_recommended_materials(self):
        from backend import resume_roles
        plan = {'id': 'synthetic', 'candidates': [{'id': 'keep', 'status': 'main'}, {'id': 'drop', 'status': 'exclude'}]}
        with patch.object(resume_roles, 'create_plan', AsyncMock(return_value=plan)), \
             patch.object(resume_roles, 'generate_plan', AsyncMock(return_value={'personalInfo': {}})) as generate:
            row = task('automatic')
            result = await agent.execute(row, 'prepare_resume', {'title': '研究助理', 'jd': '整理文献', 'research': False, 'direction': 'ai-app'})
        self.assertEqual(generate.call_args.args[1].selected_ids, ['keep'])
        self.assertTrue(result['resume_id'].startswith('r-chat-'))

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
from uuid import uuid4

from backend import file_resources as files, task_acceptance as acceptance, conversation_agent as agent, job_agent as jobs
from backend.api.attachments import save_upload
from backend.runtime_paths import account_scope
from backend.tests import test_general_tools as general_fixtures, test_conversation_agent as fixtures
task=fixtures.task


class ResourceTests(unittest.IsolatedAsyncioTestCase):
    setUp=general_fixtures.GeneralToolsTests.setUp
    tearDown=general_fixtures.GeneralToolsTests.tearDown

    async def test_stable_identity_revisions_and_large_files_are_metadata_only(self):
        path=self.project/'same.pdf';path.write_bytes(b'%PDF original')
        one=files.register_path(self.row,path)
        self.assertEqual(files.register_path(task(),path)['id'],one['id'])
        self.assertEqual(files.get(one['id'])['version'],1)
        path.write_bytes(b'%PDF changed and longer')
        self.assertEqual(files.status(one),'changed')
        two=files.register_path(self.row,path)
        self.assertEqual(two['id'],one['id']);self.assertEqual(two['version'],2)
        self.assertEqual(len(files.history(two['id'])),2)
        self.assertIsNone(two.get('sha256'))
        path.unlink();self.assertEqual(files.public(two)['status'],'missing')

    async def test_concurrent_registration_is_one_identity(self):
        path=self.project/'concurrent.txt';path.write_text('original')
        rows=await asyncio.gather(*(asyncio.to_thread(files.register_path,self.row,path) for _ in range(8)))
        self.assertEqual(len({row['id'] for row in rows}),1)
        self.assertTrue(all(row['version']==1 for row in rows))

    async def test_refresh_and_listing_do_not_rescan_directory_per_attachment(self):
        save_upload('one.txt','text/plain',b'one')
        save_upload('two.txt','text/plain',b'two')
        with patch('backend.api.attachments.find_file',side_effect=AssertionError('unnecessary directory scan')):
            result=files.refresh_attachments()
            self.assertEqual(result['indexed'],2)
            self.assertEqual(len(files.listing()['items']),2)

    async def test_hash_duplicates_are_content_based_and_account_scoped(self):
        first=save_upload('同名.txt','text/plain',b'one')
        second=save_upload('同名.txt','text/plain',b'two')
        third=save_upload('不同名.txt','text/plain',b'one')
        result=files.fingerprint(first['resource_id'])
        self.assertEqual([r['id'] for r in result['duplicates']],[third['resource_id']])
        self.assertNotEqual(second['resource_id'],first['resource_id'])
        with account_scope('different-'+uuid4().hex):
            self.assertEqual(files.listing()['total'],0)
            with self.assertRaises(ValueError):files.get(first['resource_id'])

    async def test_parse_uses_resource_id_and_refuses_stale_versions(self):
        meta=save_upload('原件.txt','text/plain','原文信息'.encode())
        args=agent.TOOLS.validate('parse_document',{'resource_id':meta['resource_id']})
        result=await agent.execute(self.row,'parse_document',args)
        self.assertIn('原文信息',result['text']);self.assertEqual(result['resource_id'],meta['resource_id'])
        files.resolve(files.get(meta['resource_id'])).write_text('changed')
        with self.assertRaisesRegex(ValueError,'变化'):await agent.execute(self.row,'parse_document',args)

    async def test_word_delivery_rechecks_structure_and_survives_observation_truncation(self):
        from backend.agent_file_delivery import enrich
        from backend.agent_documents import create_document
        store=jobs.TaskStore();store.save(self.row)
        args={'title':'交付记录','content':'# 进展\n真实的合成内容','format':'docx'}
        result=await create_document(self.row,args)
        enrich(self.row,'create_document',args,result)
        acceptance.capture(self.row,'create_document',args,result);store.save(self.row)
        self.row['observations']=[]
        self.assertEqual(acceptance.finish(self.row,'已生成','delivered')['status'],'passed')
        requirement=next(iter(self.row['delivery_requirements'].values()))
        path=files.resolve(files.get(requirement['id']))
        path.write_bytes(b'not a word document')
        self.assertEqual(acceptance.evaluate(self.row)['status'],'needs_attention')
        with self.assertRaises(ValueError):acceptance.finish(self.row,'已生成','delivered')

    async def test_todo_fields_and_missing_rows_cannot_be_reported_success(self):
        args=agent.TOOLS.validate('create_todo',{'title':'核对资料','due_at':'2026-12-04'})
        result=await agent.execute(self.row,'create_todo',args)
        acceptance.capture(self.row,'create_todo',args,result)
        self.assertEqual(acceptance.evaluate(self.row)['status'],'passed')
        agent.todo_store.delete(result['todo_id'])
        with self.assertRaises(ValueError):acceptance.finish(self.row,'已创建','delivered')
        honest=acceptance.finish(self.row,'待办保存结果已丢失，请核对','partial')
        self.assertEqual(honest['status'],'needs_attention')

    async def test_failure_is_not_replayed_and_unexecuted_deliveries_are_blocked(self):
        acceptance.capture(self.row,'create_document',{}, {'error':'synthetic failure'})
        self.assertEqual(acceptance.finish(self.row,'文档未能生成','blocked')['status'],'needs_attention')
        fresh=task();fresh['input']['text']='帮我生成Word文档'
        with self.assertRaisesRegex(ValueError,'缺少'):acceptance.finish(fresh,'已生成')
        self.assertEqual(fresh['acceptance']['status'],'needs_attention')
        restored=agent.prepare_restore(self.row)
        self.assertEqual(restored['delivery_requirements'],{})
        self.assertIsNone(restored['acceptance'])

    async def test_corrupt_office_and_wrong_title_fail_format_check(self):
        from backend.agent_documents import document_bytes
        path=self.project/'result.docx';path.write_bytes(b'PK invalid archive')
        with self.assertRaises(Exception):acceptance.file_structure(path)
        path.write_bytes(document_bytes({'title':'原题','content':'正文','format':'docx'}))
        with self.assertRaisesRegex(ValueError,'标题'):acceptance.file_structure(path,'不同的标题')

    async def test_catalogue_failure_does_not_discard_a_durable_upload(self):
        import sqlite3
        from backend.api.attachments import find_file
        with patch('backend.file_resources.register_attachment',side_effect=sqlite3.OperationalError('synthetic unavailable')):
            meta=save_upload('保留的原件.txt','text/plain',b'original retained')
        self.assertEqual(meta['resource_status'],'pending')
        self.assertEqual(find_file(meta['file_id']).read_bytes(),b'original retained')
        files.refresh_attachments()
        self.assertEqual(files.listing('保留的原件')['total'],1)

    async def test_combined_request_cannot_finish_after_only_one_deliverable(self):
        self.row['input']['text']='创建待办，再生成Word文档'
        args=agent.TOOLS.validate('create_todo',{'title':'资料核对'})
        result=await agent.execute(self.row,'create_todo',args)
        acceptance.capture(self.row,'create_todo',args,result)
        with self.assertRaisesRegex(ValueError,'交付验收'):acceptance.finish(self.row,'已完成全部任务','delivered')
        self.assertTrue(any(c['kind']=='requested' and c['label']=='Word文档' for c in self.row['acceptance']['checks']))
        self.row['messages'].append({'role':'user','content':'取消Word，只需要待办'})
        self.assertEqual(acceptance.finish(self.row,'待办已保存','delivered')['status'],'passed')

    async def test_question_about_creation_does_not_require_writing_a_file(self):
        row=task();row['input']['text']='解释如何创建Word文档'
        self.assertEqual(acceptance.finish(row,'可以在对话中提出需求。')['status'],'not_applicable')

    async def test_knowledge_lookup_does_not_require_an_unrequested_source_file(self):
        row=task();row['input']['text']='查找知识库资料，生成PPT'
        self.assertEqual(acceptance.requested(row),{'pptx'})


class ResourceEndpoints(unittest.TestCase):
    setUp=fixtures.EndpointTests.setUp
    tearDown=fixtures.EndpointTests.tearDown
    register=fixtures.EndpointTests.register

    def test_resources_are_private_and_references_follow_actual_todos(self):
        self.assertEqual(self.client.get('/api/file-resources').status_code,401)
        alice=self.register('ResourceAlice')
        with account_scope(alice):
            meta=save_upload('原件.txt','text/plain',b'synthetic')
            from backend.memory.schema import Attachment
            from backend.todos import TodoInput,todo_store
            todo=todo_store.create(TodoInput(title='使用附件',attachments=[Attachment.model_validate(meta)]))
        item=self.client.get('/api/file-resources/'+meta['resource_id']).json()
        self.assertTrue(any(r['kind']=='todo' and r['id']==todo.id for r in item['references']))
        self.assertEqual(self.client.get(item['download']).content,b'synthetic')
        self.assertNotIn('locator',item)
        self.register('ResourceBob')
        self.assertEqual(self.client.get('/api/file-resources').json()['total'],0)
        self.assertEqual(self.client.get(item['download']).status_code,404)

    def test_revoked_access_and_old_versions_cannot_download(self):
        from backend import general_tools
        alice=self.register('ResourceVersion')
        external=tempfile.TemporaryDirectory();self.addCleanup(external.cleanup)
        path=Path(external.name)/'local.txt';path.write_text('first')
        with account_scope(alice):
            general_tools.save_grants([external.name]);one=files.register_path(task(),path)
        url=f'/api/file-resources/{one["id"]}/download?version=1'
        self.assertEqual(self.client.get(url).content,b'first')
        path.write_text('a changed file')
        self.assertEqual(self.client.get(url).status_code,409)
        with account_scope(alice):
            two=files.register_path(task(),path);general_tools.save_grants([])
        self.assertEqual(self.client.get(f'/api/file-resources/{two["id"]}/download?version=2').status_code,404)

    def test_refresh_and_filename_search_are_offline_and_bounded(self):
        alice=self.register('ResourceRefresh')
        with account_scope(alice):save_upload('雷达资料.pdf','application/pdf',b'%PDF synthetic')
        self.assertEqual(self.client.post('/api/file-resources/refresh').status_code,200)
        result=self.client.get('/api/file-resources',params={'q':'雷达','limit':1}).json()
        self.assertEqual(result['total'],1);self.assertEqual(len(result['items']),1)
        self.assertEqual(self.client.get('/api/file-resources',params={'limit':1000}).status_code,422)

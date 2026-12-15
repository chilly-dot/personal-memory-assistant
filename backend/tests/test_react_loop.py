"""Native tool protocol, observation recovery and approval checkpoints; no paid model."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx

from backend import conversation_agent as agent, job_agent as jobs
from backend.llm.client import OpenAICompatClient
from backend.runtime_paths import account_scope
from backend.tests.test_conversation_agent import task, decision


def tool_response(name, args, identity='call-1'):
    return httpx.Response(200, request=httpx.Request('POST','https://model.invalid/chat/completions'),
        json={'choices':[{'message':{'tool_calls':[{'id':identity,'type':'function',
            'function':{'name':name,'arguments':json.dumps({'action_summary':'检查真实结果',**args},ensure_ascii=False)}}]}}]})


class NativeClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_tools_use_current_model_and_omit_private_reasoning(self):
        client=OpenAICompatClient()
        with patch.object(client,'_llm_cfg',return_value={'base_url':'https://model.invalid/v1','api_key':'synthetic','model':'configured-model'}), \
             patch('backend.llm.client.post_model_json',AsyncMock(return_value=tool_response('list_todos',{}))) as post:
            result=json.loads(await client.chat([{'role':'user','content':'查待办'}],tools=agent.native_tools()))
        self.assertEqual(result['tool'],'list_todos')
        self.assertEqual(result['native_call']['id'],'call-1')
        self.assertEqual(post.call_args.kwargs['json']['model'],'configured-model')
        self.assertEqual(post.call_args.kwargs['json']['tool_choice'],'required')
        self.assertFalse(post.call_args.kwargs['json']['parallel_tool_calls'])

    async def test_unsupported_provider_and_ignored_tools_are_explicit(self):
        responses=[httpx.Response(400,request=httpx.Request('POST','https://model.invalid'),json={'error':'unsupported tools'}),
                   httpx.Response(200,request=httpx.Request('POST','https://model.invalid'),json={'choices':[{'message':{'content':'直接伪称已保存'}}]})]
        client=OpenAICompatClient()
        for response in responses:
            with patch.object(client,'_llm_cfg',return_value={'base_url':'https://model.invalid','api_key':'synthetic'}), \
                 patch('backend.llm.client.post_model_json',AsyncMock(return_value=response)):
                with self.assertRaisesRegex(RuntimeError,'工具调用'):
                    await client.chat([],tools=agent.native_tools())


class ReactLoopTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.patch=patch('backend.runtime_paths.ROOT_DATA_DIR',Path(self.temp.name));self.patch.start()
        self.env=patch.dict(os.environ,{'PM_SKILLS_DIR':str(Path(self.temp.name)/'skills')});self.env.start()
        self.scope=account_scope('react-'+uuid4().hex);self.scope.__enter__()

    def tearDown(self):
        self.scope.__exit__(None,None,None);self.env.stop();self.patch.stop();self.temp.cleanup()

    async def test_native_tool_observation_and_approval_resume_pairing(self):
        row=task('full');store=jobs.TaskStore();store.save(row)
        cfg={'base_url':'https://model.invalid','api_key':'synthetic','model':'configured'}
        outputs=[tool_response('list_todos',{},'read'),tool_response('create_todo',{'title':'需确认的待办'},'write')]
        post=AsyncMock(side_effect=outputs)
        with patch.object(agent.llm_client,'_llm_cfg',return_value=cfg), \
             patch('backend.llm.client.post_model_json',post), \
             patch('backend.llm.transport.stream_model_json',post):
            await agent.run(store,row['id'])
        row=store.get(row['id'])
        self.assertEqual(row['status'],'waiting_approval');self.assertEqual(agent.todo_store.list('all'),[])
        sent=post.call_args.kwargs['json']['messages']
        self.assertEqual(sent[-2]['tool_calls'][0]['id'],'read')
        self.assertEqual(sent[-1]['tool_call_id'],'read')
        pending=row['pending'];row['status']='running';store.save(row)
        post=AsyncMock(return_value=tool_response('finish',{'message':'已保存'},'done'))
        with patch.object(agent.llm_client,'_llm_cfg',return_value=cfg), \
             patch('backend.llm.client.post_model_json',post), \
             patch('backend.llm.transport.stream_model_json',post):
            await agent.run(store,row['id'],pending)
        row=store.get(row['id'])
        self.assertEqual(row['status'],'completed');self.assertEqual(len(agent.todo_store.list('all')),1)
        sent=post.call_args.kwargs['json']['messages']
        self.assertEqual(sent[-1]['tool_call_id'],'write')
        self.assertIn('todo_id',json.loads(sent[-1]['content']))
        self.assertNotIn('open_tool_call',row)

    async def test_exceeds_previous_step_limits_without_pausing(self):
        row=task();row['calls']=98;store=jobs.TaskStore();store.save(row)
        outputs=[decision('list_todos')]*15+[decision('finish',message='查询完成')]
        with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=outputs)):
            await agent.run(store,row['id'])
        row=store.get(row['id'])
        self.assertEqual(row['status'],'completed');self.assertEqual(row['calls'],114)

    async def test_tool_error_is_observed_and_model_changes_plan(self):
        row=task();store=jobs.TaskStore();store.save(row)
        with patch.object(agent,'execute',AsyncMock(side_effect=[RuntimeError('来源暂不可用'),[]])), \
             patch.object(agent.llm_client,'chat',AsyncMock(side_effect=[decision('search_memory',{'query':'项目'}),
                decision('list_todos'),decision('finish',message='已改用待办查询')])) as model:
            await agent.run(store,row['id'])
        row=store.get(row['id'])
        self.assertEqual(row['status'],'completed')
        self.assertEqual(row['observations'][0]['result']['error'],'来源暂不可用')
        context=json.loads(model.call_args_list[1].args[0][1]['content'])
        self.assertIn('error',context['observations'][0]['result'])

    async def test_failed_approved_write_needs_new_confirmation(self):
        row=task();store=jobs.TaskStore();store.save(row)
        with patch.object(agent,'execute',AsyncMock(side_effect=RuntimeError('写入失败'))) as execute, \
             patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('create_todo',{'title':'重新保存'}))):
            await agent.run(store,row['id'],{'tool':'create_todo','arguments':{'title':'首次保存'}})
        row=store.get(row['id'])
        self.assertEqual(execute.await_count,1)
        self.assertEqual(row['status'],'waiting_approval')
        self.assertTrue(row['observations'][0]['result']['may_have_written'])

    async def test_todo_patch_preserves_unmentioned_fields_and_delete_is_gated(self):
        original=agent.todo_store.create(agent.TodoInput(title='原事项',notes='原说明',due_at='2027-01-01',priority='high'))
        row=task();args=agent.validate_decision(row,agent.Decision(tool='update_todo',reason='修改名称',
            arguments={'item_id':original.id,'title':'新事项'}))
        await agent.execute(row,'update_todo',args)
        changed=agent.todo_store.get(original.id)
        self.assertEqual((changed.notes,changed.due_at,changed.priority),('原说明','2027-01-01','high'))
        store=jobs.TaskStore();store.save(row)
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('delete_todo',{'item_id':original.id}))):
            await agent.run(store,row['id'])
        self.assertEqual(store.get(row['id'])['status'],'waiting_approval')
        self.assertIsNotNone(agent.todo_store.get(original.id))

    async def test_attachment_pagination_and_account_isolation(self):
        from backend.api.attachments import save_upload
        meta=save_upload('note.txt','text/plain',('甲'*12010).encode())
        row=task();first=await agent.execute(row,'read_attachment',{'file_id':meta['file_id'],'offset':0})
        self.assertEqual(first['next_offset'],12000)
        last=await agent.execute(row,'read_attachment',{'file_id':meta['file_id'],'offset':12000})
        self.assertEqual(last['text'],'甲'*10);self.assertIsNone(last['next_offset'])
        with account_scope('another-account'):
            with self.assertRaises(ValueError):
                await agent.execute(row,'read_attachment',{'file_id':meta['file_id'],'offset':0})

    async def test_plain_reply_finishes_without_tools_or_personal_fact_write(self):
        row=task();store=jobs.TaskStore();store.save(row)
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('finish',message='你好'))), \
             patch.object(agent,'execute',AsyncMock()) as execute, \
             patch.object(agent.semantic_memory,'write',AsyncMock()) as write:
            await agent.run(store,row['id'])
        self.assertEqual(store.get(row['id'])['reply'],'你好')
        execute.assert_not_awaited();write.assert_not_awaited()

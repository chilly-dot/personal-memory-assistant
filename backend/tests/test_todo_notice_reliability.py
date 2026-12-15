"""Notice extraction recovery and durable writes, with isolated data and fake models."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from backend import conversation_agent as agent, job_agent as jobs
from backend.api import conversation_agent as api
from backend.api import settings as settings_api
from backend.llm.client import ModelOutputError, OpenAICompatClient
from backend.runtime_paths import account_scope
from backend.tests.test_conversation_agent import task, decision
from backend.tests.test_react_loop import tool_response
from backend.todo_chat import explicit_todo_request
from backend.todos import TodoBatch, TodoInput
from backend.tool_validation import validation_feedback


NOTICE = ('@全体成员 职业生涯规划专题分享 | 秋季学期【职业素质教育课程】(二） '
          '讲座主题：智创江苏·数聚未来——AIGC行业变革、创作实践与菁创营赛事解读 '
          '主讲人：王帅，东南大学计算机科学与工程学院青年首席教授、博士生导师、国家级青年人才 '
          '【活动时间】2026 年 10 月 27 日（周二）下午 14：00 '
          '【活动地点】九龙湖校区信息大楼一楼阶梯报告厅（南京专硕同学线下参与） '
          '【活动名额】线下名额（26级南京专硕）限70人（需点报名链接报名），线上（26级无锡专硕）名额不限量。 '
          '【线上参会】 #腾讯会议：781-435-895 '
          '【报名链接】10.27智创江苏·数聚未来_活动报名表 https://docs.qq.com/form/page/DR05XdHpBdHV0T2hm '
          '注意：职业素质教育课程要求为：线上线下同时的场次，南京校区同学必须线下参加，无锡校区同学需线上参加，'
          '且参会时长不少于活动时长的 90%；线上参会同学入会后必须将腾讯会议昵称改为学号+姓名，否则影响考勤；'
          '纯线上场次，两校区同学均需线上参加，参会时长要求同上；课程出勤要求为每学期需完成 3 次有效参会。'
          '仅专硕同学有参会要求。将这个信息存入待办')
ITEM = {'title':'参加“智创江苏·数聚未来”AIGC专题讲座', 'due_at':None,
        'notes':'活动时间：2026-10-27 14:00，北京时间；未提供报名截止。\n'
                '南京专硕：九龙湖校区信息大楼一楼阶梯报告厅，26级线下限70人，需报名。\n'
                '无锡专硕线上参加，腾讯会议781-435-895，昵称为学号+姓名；参会不少于90%。\n'
                '报名：https://docs.qq.com/form/page/DR05XdHpBdHV0T2hm\n'
                '课程要求仅适用专硕，每学期3次有效参会；校区待用户核对。',
        'priority':'normal', 'repeat':'none'}


class NoticeRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patches = [patch('backend.runtime_paths.ROOT_DATA_DIR', Path(self.temp.name)),
                        patch.dict(os.environ, {'PM_SKILLS_DIR':str(Path(self.temp.name)/'skills')})]
        for p in self.patches:
            p.start()
        self.scope = account_scope('notice-'+uuid4().hex)
        self.scope.__enter__()
        self.store = jobs.TaskStore()

    def tearDown(self):
        self.scope.__exit__(None,None,None)
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def row(self):
        row = task()
        row['input']['text'] = NOTICE
        row['messages'] = [{'role':'user','content':NOTICE}]
        self.store.save(row)
        return row

    async def test_field_error_enables_one_targeted_model_repair(self):
        row = self.row()
        broken = {**ITEM,'due_at':'2026年10月27日 下午14：00'}
        outputs = [decision('create_todos',{'items':[broken]}),decision('create_todos',{'items':[ITEM]})]
        with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=outputs)) as model:
            await agent.run(self.store,row['id'])
        saved = self.store.get(row['id'])
        self.assertEqual(saved['status'],'waiting_approval')
        self.assertEqual(agent.todo_store.list('all'),[])
        context = json.loads(model.call_args_list[1].args[0][1]['content'])
        issue = context['observations'][-1]['result']
        self.assertEqual(issue['errors'][0]['field'],'items.0.due_at')
        self.assertIn('YYYY-MM-DD',issue['errors'][0]['hint'])
        self.assertEqual(context['todo_repair']['arguments']['items'][0]['notes'],ITEM['notes'])
        self.assertNotIn('todo_repair',saved)

    async def test_repeated_invalid_output_keeps_full_editable_draft_and_never_writes(self):
        row = self.row()
        broken = {**ITEM,'title':NOTICE}
        cfg = {'base_url':'https://model.invalid','api_key':'synthetic','model':'test'}
        model=AsyncMock(side_effect=[tool_response('create_todos',{'items':[broken]},'bad-1'),tool_response('create_todos',{'items':[broken]},'bad-2')])
        with patch.object(agent.llm_client,'_llm_cfg',return_value=cfg), \
             patch('backend.llm.client.post_model_json',model), \
             patch('backend.llm.transport.stream_model_json',model):
            await agent.run(self.store,row['id'])
        saved = self.store.get(row['id'])
        self.assertEqual(model.await_count,2)
        self.assertEqual(saved['status'],'waiting_approval')
        self.assertTrue(saved['pending']['requires_edit'])
        self.assertEqual(saved['pending']['arguments']['items'][0]['title'],NOTICE)
        self.assertEqual(saved['input']['text'],NOTICE)
        self.assertEqual(agent.todo_store.list('all'),[])
        self.assertNotIn('open_tool_call',saved)
        sent = model.call_args_list[1].kwargs['json']['messages']
        self.assertEqual(sent[-1]['tool_call_id'],'bad-1')
        self.assertEqual(json.loads(sent[-1]['content'])['errors'][0]['field'],'items.0.title')
        # Clicking approve without fixing the invalid field must not bypass validation.
        with self.assertRaises(HTTPException) as error:
            await api.approve(row['id'],api.ApprovalInput(approve=True))
        self.assertIn('items.0.title',error.exception.detail)
        self.assertEqual(agent.todo_store.list('all'),[])
        before = self.store.get(row['id'])['pending']
        with self.assertRaises(HTTPException):
            await api.approve(row['id'],api.ApprovalInput(approve=True,arguments={'items':[{'title':''}]}))
        self.assertEqual(self.store.get(row['id'])['pending'],before)
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('finish',message='已保存'))):
            await api.approve(row['id'],api.ApprovalInput(approve=True,arguments={'items':[ITEM]}))
            await jobs.ACTIVE[jobs.task_key(self.store,row['id'])]
        saved = self.store.get(row['id'])
        self.assertEqual(saved['status'],'completed')
        items = agent.todo_store.list('all')
        self.assertEqual(len(items),1)
        self.assertEqual(items[0].notes,ITEM['notes'])
        self.assertIsNone(items[0].due_at)

    async def test_retries_reordered_batches_and_single_tool_reuse_ids_after_restart(self):
        row = self.row()
        second = {**ITEM,'title':'核对学期课程出勤记录'}
        args = agent.TOOLS.validate('create_todos',{'items':[ITEM,second]})
        first = await agent.execute(row,'create_todos',args)
        agent.todo_store.complete(first['todo_ids'][0])
        row['calls'] += 10
        self.store.save(row)
        restored = jobs.TaskStore().get(row['id'])
        reversed_args = agent.TOOLS.validate('create_todos',{'items':[second,ITEM]})
        again = await agent.execute(restored,'create_todos',reversed_args)
        self.assertEqual(first['todo_ids'],list(reversed(again['todo_ids'])))
        single = await agent.execute(restored,'create_todo',agent.TOOLS.validate('create_todo',ITEM))
        self.assertEqual(single['todo_id'],first['todo_ids'][0])
        self.assertEqual(agent.todo_store.get(single['todo_id']).status,'completed')
        self.assertEqual(len(agent.todo_store.list('all')),2)
        other = self.row()
        await agent.execute(other,'create_todo',agent.TOOLS.validate('create_todo',ITEM))
        self.assertEqual(len(agent.todo_store.list('all')),3)

    async def test_successful_write_receipt_survives_followup_model_failure(self):
        row = self.row()
        pending = {'tool':'create_todos','arguments':agent.TOOLS.validate('create_todos',{'items':[ITEM]})}
        with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=httpx.ConnectError('private-value'))):
            await agent.run(self.store,row['id'],pending)
        saved = self.store.get(row['id'])
        self.assertEqual(saved['status'],'failed')
        self.assertEqual(len(saved['observations'][0]['result']['todo_ids']),1)
        self.assertEqual(len(agent.todo_store.list('all')),1)
        self.assertNotIn('private-value',json.dumps(saved))


class NoticeValidationTests(unittest.TestCase):
    def test_validation_errors_do_not_echo_input_or_exception_context(self):
        try:
            TodoBatch(items=[{**ITEM,'title':'private-content'*50}])
        except ValidationError as exc:
            issue = validation_feedback(exc,'create_todos')
        self.assertEqual(issue['errors'][0]['field'],'items.0.title')
        self.assertIn('180',issue['errors'][0]['hint'])
        self.assertNotIn('private-content',json.dumps(issue))
        try:
            TodoInput(title='normal',due_at='private-date')
        except ValidationError as exc:
            issue = validation_feedback(exc,'create_todo')
        self.assertNotIn('private-date',json.dumps(issue))
        json.dumps(issue)

    def test_save_todo_intent_and_negations(self):
        for value in ('将这个信息存入待办','把通知保存为待办','将讲座记录到待办','把通知存为待办'):
            self.assertTrue(explicit_todo_request(value),value)
            self.assertFalse(explicit_todo_request('不要'+value),value)


class ModelOutputTests(unittest.IsolatedAsyncioTestCase):
    async def test_truncated_or_empty_response_has_specific_error_code(self):
        cfg = {'base_url':'https://model.invalid','api_key':'synthetic','model':'test'}
        for data,code in [({'choices':[{'finish_reason':'length','message':{'tool_calls':[]}}]},'MODEL_OUTPUT_TRUNCATED'),
                          ({'choices':[]},'MODEL_EMPTY_RESPONSE')]:
            response = httpx.Response(200,request=httpx.Request('POST','https://model.invalid'),json=data)
            with patch.object(OpenAICompatClient,'_llm_cfg',return_value=cfg), \
                 patch('backend.llm.client.post_model_json',AsyncMock(return_value=response)):
                with self.assertRaises(ModelOutputError) as error:
                    await OpenAICompatClient().chat([],tools=agent.native_tools())
            self.assertEqual(validation_feedback(error.exception)['code'],code)

    async def test_tools_probe_checks_real_arguments_without_dispatching(self):
        from types import SimpleNamespace
        cfg = {'base_url':'https://model.invalid','api_key':'synthetic','model':'test'}
        outputs = [tool_response('validate_todo',{'title':'测试待办','due_at':'2026-10-27T14:00'}),
                   tool_response('validate_todo',{'title':'测试待办','due_at':'2026年10月27日'}),
                   httpx.Response(200,request=httpx.Request('POST','https://model.invalid'),
                       json={'choices':[{'message':{'content':'pong'}}]})]
        with patch.object(settings_api,'config',SimpleNamespace(settings={'llm':cfg})), \
             patch.object(agent,'execute',AsyncMock()) as execute, \
             patch.object(settings_api,'post_model_json',AsyncMock(side_effect=outputs)) as post:
            # Fixture helper adds action_summary for agent tests; the probe deliberately accepts only its own schema.
            first = outputs[0].json()
            first['choices'][0]['message']['tool_calls'][0]['function']['arguments'] = json.dumps(
                {'title':'测试待办','due_at':'2026-10-27T14:00'})
            outputs[0] = httpx.Response(200,request=httpx.Request('POST','https://model.invalid'),json=first)
            post.side_effect = outputs
            result = await settings_api.test_tools()
            self.assertTrue(result['native_tools'])
            for _ in range(2):
                with self.assertRaises(HTTPException) as error:
                    await settings_api.test_tools()
                self.assertEqual(error.exception.status_code,502)
            execute.assert_not_awaited()
            self.assertEqual(post.call_args.kwargs['json']['tool_choice'],'required')

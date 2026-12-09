"""Adaptive interview checkpoints and answer evidence, using synthetic data only."""
import asyncio
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import accounts, interview_agent as agent, job_agent as jobs
from backend.api import backup
from backend.main import app
from backend.runtime_paths import account_scope
from backend.tests.test_job_agent import JD, task as job_task


ANSWER = '我会先写边界输入测试，再验证异常处理。'


def review(answer=ANSWER):
    return {'clarity':'good', 'correctness':'partial', 'depth':'needs_work',
            'findings':[{'quote':answer[:8], 'comment':'有测试思路，但还需举例说明预期结果。'}],
            'improvement':'给出具体边界输入与期望返回值。',
            'reference_answer':'以假设接口为例，列出空值、非法类型和超限输入。',
            'practice_title':'编写边界输入测试', 'practice_notes':'用三个输入案例验证返回值和异常。'}


def turn(number=1, answered=False, reviewed=False):
    return {'number':number, 'question':f'第{number}题：你如何验证接口异常？', 'topic':'接口测试',
            'difficulty':'basic', 'answer':ANSWER if answered else '',
            'review':review() if reviewed else None}


def task():
    row = job_task()
    row.update(kind='interview', input=agent.InterviewInput(title='后端工程师',jd=JD,rounds=3).model_dump(),
               turns=[], searches=0, report=None, end_requested=False, job_task_id='', selected_resume_id='')
    return row


def decision(tool, **kwargs):
    return json.dumps({'tool':tool, 'reason':'合成测试', **kwargs}, ensure_ascii=False)


class ExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patch = patch('backend.runtime_paths.ROOT_DATA_DIR',self.root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop(); self.temp.cleanup()

    async def run_outputs(self, row, outputs):
        store = jobs.TaskStore(); store.save(row)
        with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=outputs)) as model:
            await agent.run(store,row['id'])
        return store.get(row['id']), model

    async def test_ask_wait_and_adapt_to_saved_answer(self):
        row, _ = await self.run_outputs(task(),[decision('ask_question',question='请解释异常处理策略？',topic='异常处理')])
        self.assertEqual(row['status'],'waiting_input')
        row['turns'][-1]['answer'] = ANSWER; row['status'] = 'running'
        row, model = await self.run_outputs(row,[decision('evaluate_answer'),json.dumps(review())])
        self.assertEqual(row['status'],'waiting_review')
        self.assertEqual(len(row['turns']),1)
        self.assertEqual(model.await_count,2)
        row['status'] = 'running'
        row, model = await self.run_outputs(row,[decision('ask_question',question='异常如何分类并验证？',difficulty='intermediate')])
        self.assertEqual(row['status'],'waiting_input')
        self.assertEqual(row['turns'][1]['difficulty'],'intermediate')
        context = json.loads(model.call_args_list[-1].args[0][-1]['content'])
        self.assertEqual(context['turns'][0]['answer'],ANSWER)
        self.assertEqual(context['turns'][0]['review']['depth'],'needs_work')
        self.assertFalse((self.root/'todos.json').exists())

    async def test_fabricated_answer_quote_is_repaired_before_next_question(self):
        row = task(); row['turns'] = [turn(answered=True)]
        wrong = review(); wrong['findings'][0]['quote'] = '我已经部署了一百万请求'
        outputs = [decision('evaluate_answer'),json.dumps(wrong),decision('ask_question',question='不能跳过反馈吗？'),
                   decision('evaluate_answer'),json.dumps(review()),decision('ask_question',question='如何验证超时场景？')]
        row, _ = await self.run_outputs(row,outputs)
        self.assertEqual(row['status'],'waiting_review')
        self.assertEqual(len(row['turns']),1)
        self.assertNotIn('一百万',json.dumps(row['turns']))
        self.assertTrue(any(e['tool']=='validation' for e in row['events']))

    async def test_finish_at_round_limit_and_idempotent_practice(self):
        row = task(); row['turns'] = [turn(i,True,True) for i in range(1,4)]
        with account_scope('interview-practice'):
            row, _ = await self.run_outputs(row,[decision('finish')])
            self.assertEqual(row['status'],'completed'); self.assertFalse(row['report']['early_end'])
            self.assertEqual(row['todo_ids'],[])
            first = agent.save_todos(row); second = agent.save_todos(row)
            self.assertEqual(first,second); self.assertEqual(len(first),3)

    async def test_early_finish_does_not_evaluate_unanswered_question(self):
        row = task(); row['turns'] = [turn(1,True,True),turn(2)]; row['end_requested'] = True
        row, _ = await self.run_outputs(row,[decision('finish')])
        self.assertEqual(row['report']['reviewed_rounds'],1)
        self.assertTrue(row['report']['early_end'])
        self.assertIsNone(row['turns'][1]['review'])

    async def test_search_budget_cannot_loop_forever(self):
        row = task(); row['searches'] = 3
        row, model = await self.run_outputs(row,[decision('search_memory',query='Python')]*3)
        self.assertEqual(row['status'],'failed'); self.assertEqual(model.await_count,3)

    async def test_network_failure_does_not_lose_answer_or_leak_secret(self):
        import httpx
        row = task(); row['turns'] = [turn(answered=True)]
        error = httpx.ConnectError('secret-token-url')
        store = jobs.TaskStore(); store.save(row)
        with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=error)):
            await agent.run(store,row['id'])
        saved = store.get(row['id'])
        self.assertEqual(saved['turns'][0]['answer'],ANSWER)
        self.assertNotIn('secret-token-url',json.dumps(saved))
        saved['status'] = 'running'; store.save(saved)
        self.assertEqual(jobs.recovered(store,store.get(saved['id']))['status'],'interrupted')

    async def test_shared_agent_busy_guard_and_cancel_cleanup(self):
        entered = asyncio.Event()
        async def slow(*args,**kwargs):
            entered.set(); await asyncio.Future()
        with account_scope('interview-busy'), patch.object(agent.llm_client,'chat',side_effect=slow):
            row = agent.create({'title':'后端','jd':JD})
            await entered.wait()
            self.assertTrue(accounts._busy.get('interview-busy'))
            with self.assertRaises(ValueError): jobs.create_task({'title':'后端','jd':JD})
            runner = jobs.ACTIVE[jobs.task_key(jobs.TaskStore(),row['id'])]
            runner.cancel()
            with self.assertRaises(asyncio.CancelledError): await runner
            await asyncio.sleep(0)
            self.assertFalse(accounts._busy.get('interview-busy'))

    async def test_job_and_resume_snapshot_are_copied_not_modified(self):
        from backend.api.resume import _atomic_write_json,_resume_file
        store = jobs.TaskStore(); original = job_task(); original['status'] = 'completed'; store.save(original)
        _atomic_write_json(_resume_file('r-test'),{'name':'合成简历','state':{
            'personalInfo':{'phone':'private-phone'}, 'projects':[{'projectName':'接口项目'}],
            'pendingProjects':[{'projectName':'未经核对项目'}], 'skills':[]}})
        before = _resume_file('r-test').read_bytes()
        with patch.object(agent,'launch'):
            row = agent.create({'rounds':3},original['id'],'r-test')
        self.assertEqual(row['input']['jd'],JD)
        self.assertIn('接口项目',row['sources']['resume-snapshot']['text'])
        self.assertNotIn('private-phone',json.dumps(row)); self.assertNotIn('未经核对项目',json.dumps(row))
        row['sources']['project-1']['text'] = '已改变的测试快照'
        self.assertNotEqual(row['sources'],store.get(original['id'])['sources'])
        self.assertEqual(before,_resume_file('r-test').read_bytes())

    async def test_backup_round_trip_and_invalid_replace_are_atomic(self):
        with account_scope('interview-backup'):
            store = jobs.TaskStore(); row = task(); row['turns'] = [turn(1,True,True),turn(2)]; store.save(row)
            entries = dict(backup._export_entries(['agents'],''))
        with account_scope('interview-restored'):
            result = await backup._import_entries(entries,{'agents'},'merge')
            self.assertEqual(result['imported']['agents'],1)
            store = jobs.TaskStore(); restored = store.get(row['id'])
            self.assertEqual(restored['status'],'interrupted')
            self.assertEqual(restored['turns'][0]['answer'],ANSWER)
            self.assertEqual(restored['input']['rounds'],3)
            bad = copy.deepcopy(row); bad['turns'][0]['review']['findings'][0]['quote']='虚构回答'
            with self.assertRaises(ValueError): store.restore([bad],'replace')
            self.assertEqual(store.get(row['id'])['turns'],restored['turns'])

    async def test_retry_preserves_parent_and_evaluates_only_fixed_question(self):
        store = jobs.TaskStore(); parent = task()
        parent.update(status='completed',turns=[turn(1,True,True)])
        store.save(parent); before = store.get(parent['id'])
        child = agent.retry(store,parent,1)
        self.assertEqual(store.get(parent['id']),before)
        self.assertNotEqual(child['id'],parent['id'])
        self.assertEqual(child['turns'][0]['question'],parent['turns'][0]['question'])
        self.assertEqual(child['turns'][0]['answer'],'')
        self.assertEqual(agent.round_limit(child),1)
        improved = '我会列出空值、非法类型和超限输入，分别断言返回码并核对异常日志。'
        child['turns'][0]['answer'] = improved; child['status'] = 'running'
        new_review = review(improved); new_review.update(correctness='good',depth='good')
        child, _ = await self.run_outputs(child,[decision('evaluate_answer'),json.dumps(new_review)])
        self.assertEqual(child['status'],'waiting_review')
        comparison = agent.comparison(child)
        self.assertEqual(comparison['before_answer'],ANSWER)
        self.assertEqual(comparison['after_answer'],improved)
        self.assertEqual(comparison['dimensions'][1],{'dimension':'correctness','before':'partial','after':'good'})
        self.assertEqual(agent.available(child),['finish'])
        child['status'] = 'running'
        child, _ = await self.run_outputs(child,[decision('finish')])
        self.assertEqual(child['report']['planned_rounds'],1)
        self.assertFalse(child['report']['early_end'])
        self.assertEqual(store.get(parent['id']),before)

    async def test_summary_priorities_link_to_checked_answers(self):
        row = task(); row['turns'] = [turn(i,True,True) for i in range(1,4)]
        row['turns'][0]['review'].update(clarity='good',correctness='good',depth='good')
        row['turns'][2]['review']['correctness'] = 'needs_work'
        result = agent.report(row)
        self.assertEqual([p['round'] for p in result['practice']],[3,2,1])
        self.assertEqual([p['priority'] for p in result['practice']],['high','medium','advanced'])
        self.assertEqual(result['gaps'][0]['round'],2)
        with account_scope('summary-priorities'):
            ids = agent.save_todos(row)
            saved = {t.id: t.priority for t in agent.todo_store.list('all')}
            self.assertEqual([saved[i] for i in ids],['high','normal','low'])
        for entry in result['strengths'] + result['gaps']:
            for evidence in entry['evidence']:
                self.assertIn(evidence['quote'],row['turns'][entry['round']-1]['answer'])
        row['turns'][1]['review']['findings'][0]['quote']='虚构的回答依据'
        with self.assertRaises(ValueError): agent.report(row)

    async def test_practice_backup_checks_baseline_and_fixed_question(self):
        parent = task(); parent.update(status='waiting_review',turns=[turn(1,True,True)])
        store = jobs.TaskStore(); store.save(parent)
        child = agent.retry(store,parent,1)
        restored = jobs.prepare_restore([child])[0]
        self.assertEqual(restored['practice_origin']['turn']['answer'],ANSWER)
        self.assertEqual(restored['status'],'interrupted')
        bad = copy.deepcopy(child); bad['practice_origin']['turn']['review']['findings'][0]['quote']='错误原文'
        with self.assertRaises(ValueError): jobs.prepare_restore([bad])
        bad = copy.deepcopy(child); bad['turns'][0]['question']='擅自修改的题目？'
        with self.assertRaises(ValueError): jobs.prepare_restore([bad])


class EndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.patches = [patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),
                        patch('backend.accounts.ROOT_DATA_DIR',self.root),
                        patch.object(app.state,'allow_legacy_test_access',False)]
        for p in self.patches: p.start()
        self.client = TestClient(app); self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None,None,None)
        for p in reversed(self.patches): p.stop()
        self.temp.cleanup()

    def register(self,name):
        result = self.client.post('/api/auth/register',json={'username':name,'password':'synthetic-password'})
        self.assertEqual(result.status_code,200)
        return result.json()['account']['id']

    def seed(self,identity,row):
        with account_scope(identity): jobs.TaskStore().save(row)
        return '/api/interview-agent/tasks/'+row['id']

    def test_auth_isolation_and_type_separation(self):
        self.assertEqual(self.client.get('/api/interview-agent/tasks').status_code,401)
        alice = self.register('InterviewAlice'); row = task(); base = self.seed(alice,row)
        self.assertEqual(len(self.client.get('/api/interview-agent/tasks').json()['tasks']),1)
        self.assertEqual(self.client.get('/api/job-agent/tasks').json()['tasks'],[])
        self.assertEqual(self.client.get('/api/job-agent/tasks/'+row['id']).status_code,404)
        self.register('InterviewBob')
        self.assertEqual(self.client.get(base).status_code,404)
        self.assertEqual(self.client.get('/api/interview-agent/tasks',headers={'X-PM-Account':alice}).status_code,409)

    def test_answer_checkpoint_and_duplicate_submission(self):
        identity = self.register('InterviewAnswer'); row = task(); row.update(status='waiting_input',turns=[turn()])
        base = self.seed(identity,row)
        with patch.object(agent,'launch',side_effect=lambda store,t:store.save({**t,'status':'running'})):
            self.assertEqual(self.client.post(base+'/answer',json={'answer':' '}).status_code,422)
            self.assertEqual(self.client.post(base+'/answer',json={'answer':ANSWER}).status_code,202)
            self.assertEqual(self.client.post(base+'/answer',json={'answer':ANSWER}).status_code,409)
        with account_scope(identity): self.assertEqual(jobs.TaskStore().get(row['id'])['turns'][0]['answer'],ANSWER)

    def test_resume_unanswered_question_without_model_call(self):
        identity = self.register('InterviewResume'); row = task(); row.update(status='failed',turns=[turn()])
        base = self.seed(identity,row)
        with patch.object(agent,'launch') as launch:
            result = self.client.post(base+'/continue',json={})
        self.assertEqual(result.json()['status'],'waiting_input'); launch.assert_not_called()
        self.assertEqual(result.json()['question'],row['turns'][0]['question'])

    def test_early_finish_guard_and_export(self):
        identity = self.register('InterviewFinish'); row = task(); row.update(status='waiting_input',turns=[turn()])
        base = self.seed(identity,row)
        self.assertEqual(self.client.post(base+'/finish',json={}).status_code,422)
        self.assertEqual(self.client.post(base+'/todos',json={}).status_code,409)
        downloaded = self.client.get(base+'/download')
        self.assertIn('attachment',downloaded.headers['content-disposition'])
        self.assertEqual(downloaded.json()['kind'],'interview')
        self.assertEqual(self.client.post(base+'/cancel',json={}).json()['status'],'cancelled')

    def test_configuration_and_input_gate(self):
        self.register('InterviewConfig')
        self.assertEqual(self.client.post('/api/interview-agent/tasks',json={'title':'后端','jd':JD}).status_code,400)
        self.assertEqual(self.client.post('/api/interview-agent/tasks',json={'rounds':100}).status_code,422)

    def test_review_gate_next_followup_and_round_limit(self):
        identity = self.register('InterviewGate'); row = task()
        row.update(status='waiting_review',turns=[turn(1,True,True)])
        base = self.seed(identity,row)
        self.assertTrue(self.client.get('/api/interview-agent/capabilities').json()['review_gate'])
        with patch.object(agent,'launch',side_effect=lambda store,t:store.save({**t,'status':'running'})):
            self.assertEqual(self.client.post(base+'/next',json={'mode':'follow_up'}).status_code,202)
            self.assertEqual(self.client.post(base+'/next',json={}).status_code,409)
        with account_scope(identity):
            saved = jobs.TaskStore().get(row['id'])
            self.assertEqual(saved['next_preference'],'follow_up')
            saved.update(status='waiting_review',turns=[turn(i,True,True) for i in range(1,4)])
            jobs.TaskStore().save(saved)
        self.assertEqual(self.client.post(base+'/next',json={'mode':'follow_up'}).status_code,409)
        with patch.object(agent,'launch') as launch:
            self.assertEqual(self.client.post(base+'/next',json={'mode':'next'}).status_code,202)
            launch.assert_called_once()

    def test_recovered_review_waits_without_model_call(self):
        identity = self.register('InterviewReviewRecovery'); row = task()
        row.update(status='interrupted',turns=[turn(1,True,True)])
        base = self.seed(identity,row)
        with patch.object(agent,'launch') as launch:
            result = self.client.post(base+'/continue',json={})
        self.assertEqual(result.json()['status'],'waiting_review')
        launch.assert_not_called()

    def test_retry_endpoint_is_local_isolated_and_gated(self):
        identity = self.register('InterviewRetry'); row = task()
        row.update(status='completed',turns=[turn(1,True,True)])
        base = self.seed(identity,row)
        with patch.object(agent.llm_client,'chat') as model:
            response = self.client.post(base+'/retry',json={'round':1})
            self.assertEqual(response.status_code,201)
            model.assert_not_called()
        child = response.json()
        self.assertEqual(child['status'],'waiting_input')
        self.assertTrue(child['practice_only'])
        self.assertEqual(self.client.post(base+'/retry',json={'round':2}).status_code,409)
        old = self.client.get(base).json()
        self.assertEqual(old['turns'][0]['answer'],ANSWER)
        self.assertIn('strengths',old['report'])
        self.register('InterviewRetryOther')
        self.assertEqual(self.client.get('/api/interview-agent/tasks/'+child['id']).status_code,404)


if __name__ == '__main__': unittest.main()

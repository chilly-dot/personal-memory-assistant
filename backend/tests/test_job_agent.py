"""Synthetic Agent executions: evidence, recovery, isolation and side-effect idempotency."""
import asyncio
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import accounts, job_agent as agent
from backend.api import backup
from backend.main import app
from backend.runtime_paths import account_scope


JD = '要求熟悉Python和FastAPI，具备后端开发经验，能编写接口测试。'
TEXT = '负责后端开发，使用Python和FastAPI开发接口，完成12项接口测试。'
SOURCE = {'id': 'project-1', 'title': '接口项目', 'text': TEXT, 'category': 'project', 'event_time': '2025'}


def materials():
    return {'requirements': [{'quote': '熟悉Python和FastAPI', 'priority': 'must',
                             'evidence': [{'source_id': 'project-1', 'quote': '使用Python和FastAPI开发接口'}],
                             'assessment': '材料包含相关接口开发经验；熟悉程度需要面试核对。'}],
            'resume_points': [{'source_id': 'project-1', 'quote': q, 'section': section} for q, section in
                              [('负责后端开发', 'role'), ('使用Python和FastAPI开发接口', 'work'), ('完成12项接口测试', 'results')]],
            'gaps': ['补充项目时间与部署环境'], 'interview_questions': ['如何验证接口的错误处理？'],
            'preparation': [{'day': 1, 'title': '复习接口测试', 'notes': '整理边界输入与异常处理案例。'}]}


def task(identity=None):
    return {'id': identity or 'a' * 32, 'input': agent.AgentInput(title='后端工程师', jd=JD).model_dump(),
            'created_at': agent.stamp(), 'updated_at': agent.stamp(), 'status': 'running', 'sources': {'project-1': copy.deepcopy(SOURCE)},
            'materials': None, 'verification': None, 'events': [], 'answers': [], 'calls': 0,
            'question': '', 'error': '', 'resume_id': None, 'todo_ids': [], 'consecutive_errors': 0}


def decision(tool, **kwargs):
    return json.dumps({'tool': tool, 'reason': '执行合成验证', **kwargs}, ensure_ascii=False)


class ExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch('backend.runtime_paths.ROOT_DATA_DIR', Path(self.temp.name))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    async def test_model_selects_tools_and_delivers_checked_resume(self):
        store = agent.TaskStore()
        row = task()
        row['sources'] = {}
        store.save(row)
        memory = SimpleNamespace(read=AsyncMock(return_value=[SimpleNamespace(id='project-1', category='project', text=TEXT,
                                  metadata={'title':'接口项目'}, event_time='2025')]), read_by_category=AsyncMock(return_value=[]))
        outputs = [decision('search_memory', query='Python FastAPI'), decision('build_materials'),
                   json.dumps(materials()), decision('verify_materials'), decision('finish')]
        with patch.object(agent, 'semantic_memory', memory), patch.object(agent.llm_client, 'chat', AsyncMock(side_effect=outputs)):
            await agent.run(store, row['id'])
        saved = store.get(row['id'])
        self.assertEqual(saved['status'], 'completed')
        self.assertTrue(saved['verification']['passed'])
        self.assertFalse((Path(self.temp.name)/'resumes').exists())
        state = agent.resume_state(saved)
        self.assertEqual(len(state['projects']), 1)
        self.assertEqual(state['projects'][0]['role'], '负责后端开发')
        self.assertEqual(state['projects'][0]['sources'][0]['text'], TEXT)

    async def test_hallucinated_quote_fails_then_agent_repairs(self):
        store = agent.TaskStore(); row = task(); store.save(row)
        wrong = materials(); wrong['resume_points'][2]['quote'] = '完成120项接口测试'
        outputs = [decision('build_materials'), json.dumps(wrong), decision('verify_materials'),
                   decision('finish'), decision('build_materials'), json.dumps(materials()),
                   decision('verify_materials'), decision('finish')]
        with patch.object(agent.llm_client, 'chat', AsyncMock(side_effect=outputs)):
            await agent.run(store, row['id'])
        saved = store.get(row['id'])
        self.assertEqual(saved['status'], 'completed')
        self.assertTrue(any('失败' in e['message'] for e in saved['events']))
        self.assertTrue(any(e['tool'] == 'validation' for e in saved['events']))
        self.assertNotIn('120', json.dumps(saved['materials']))

    async def test_waiting_input_checkpoint_and_restart_recovery(self):
        store = agent.TaskStore(); row = task(); store.save(row)
        with patch.object(agent.llm_client, 'chat', AsyncMock(return_value=decision('request_input', question='你实际负责哪些工作？'))):
            await agent.run(store, row['id'])
        self.assertEqual(store.get(row['id'])['status'], 'waiting_input')
        row = store.get(row['id']); row['status'] = 'running'; store.save(row)
        recovered = agent.recovered(agent.TaskStore(), agent.TaskStore().get(row['id']))
        self.assertEqual(recovered['status'], 'interrupted')
        self.assertEqual(recovered['sources']['project-1']['text'], TEXT)

    async def test_tool_errors_are_bounded_and_do_not_leak_credentials(self):
        store = agent.TaskStore(); row = task(); store.save(row)
        with patch.object(agent.llm_client, 'chat', AsyncMock(return_value=decision('finish'))):
            await agent.run(store, row['id'])
        self.assertEqual(store.get(row['id'])['status'], 'failed')
        self.assertEqual(store.get(row['id'])['calls'], 3)
        row = task('b'*32); store.save(row)
        with patch.object(agent.llm_client, 'chat', AsyncMock(side_effect=RuntimeError('Bearer secret-key'))):
            await agent.run(store, row['id'])
        self.assertNotIn('secret-key', json.dumps(store.get(row['id'])))

    async def test_pause_at_budget_limit(self):
        store = agent.TaskStore(); row = task(); store.save(row)
        with patch.object(agent.llm_client, 'chat', AsyncMock(return_value=decision('search_memory', query='Python'))), \
                patch.object(agent, 'search_memory', AsyncMock(return_value='没有新的检索结果')):
            await agent.run(store, row['id'])
        self.assertEqual(store.get(row['id'])['status'], 'paused')
        self.assertEqual(store.get(row['id'])['calls'], agent.MAX_STEPS)

    async def test_cancellation_keeps_last_checkpoint(self):
        store = agent.TaskStore(); row = task(); store.save(row)
        entered = asyncio.Event()
        async def slow(*args, **kwargs):
            entered.set()
            await asyncio.Future()
        with patch.object(agent.llm_client, 'chat', side_effect=slow):
            runner = asyncio.create_task(agent.run(store, row['id']))
            await entered.wait()
            runner.cancel()
            with self.assertRaises(asyncio.CancelledError): await runner
        self.assertEqual(store.get(row['id'])['status'], 'interrupted')

    async def test_save_is_idempotent_and_preserves_manual_resume_edits(self):
        row = task(); row['materials'] = materials(); row['verification'] = {'passed': True}; row['status'] = 'completed'
        with account_scope('alice'):
            rid = agent.save_resume(row)
            path = Path(self.temp.name)/'profiles'/'alice'/'resumes'/f'{rid}.json'
            path.write_text('{"name":"人工编辑","state":{"summary":"我的修改"}}', encoding='utf-8')
            agent.save_resume(row)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['state']['summary'], '我的修改')
            first = agent.save_todos(row); second = agent.save_todos(row)
            self.assertEqual(first, second)
            self.assertEqual(len(agent.todo_store.list('all')), 1)
        with account_scope('bob'):
            self.assertEqual(agent.todo_store.list('all'), [])
            self.assertEqual(agent.TaskStore().all(), [])

    async def test_backup_uses_logical_snapshot_and_restored_tasks_require_review(self):
        store = agent.TaskStore(); row = task(); row['materials'] = materials(); row['verification'] = {'passed': True}; store.save(row)
        entries = dict(backup._export_entries(['agents'], ''))
        self.assertIn('agents/tasks.json', entries)
        self.assertFalse(any('.sqlite' in k for k in entries))
        self.assertEqual(json.loads(entries['manifest.json'])['counts']['agents']['items'], 1)
        with account_scope('restored'):
            result = await backup._import_entries(entries, {'agents'}, 'merge')
            restored = agent.TaskStore().get(row['id'])
            self.assertEqual(result['imported']['agents'], 1)
            self.assertEqual(restored['status'], 'interrupted')
            self.assertIsNone(restored['materials'])
            second = await backup._import_entries(entries, {'agents'}, 'merge')
            self.assertEqual(second['imported']['agents'], 0)

    async def test_missing_role_stays_in_pending_projects(self):
        row = task(); row['materials'] = materials()
        row['materials']['resume_points'] = [p for p in row['materials']['resume_points'] if p['section'] != 'role']
        state = agent.resume_state(row)
        self.assertEqual(state['projects'], [])
        self.assertEqual(len(state['pendingProjects']), 1)

    async def test_invalid_job_quote_or_category_is_rejected(self):
        row = task(); data = materials()
        data['requirements'][0]['quote'] = '要求精通Kubernetes'
        data['resume_points'][0]['section'] = 'skill'
        _, issues = agent.validate_materials(row, data)
        self.assertEqual(len(issues), 2)

    async def test_launch_tracks_account_busy_and_prevents_concurrent_agent(self):
        entered = asyncio.Event()
        async def slow(*args, **kwargs):
            entered.set()
            await asyncio.Future()
        with account_scope('launch-account'), patch.object(agent.llm_client, 'chat', side_effect=slow):
            row = agent.create_task({'title':'后端', 'jd':JD})
            await entered.wait()
            self.assertTrue(accounts._busy.get('launch-account'))
            with self.assertRaises(ValueError): agent.create_task({'title':'另一岗位', 'jd':JD})
            store = agent.TaskStore()
            runner = agent.ACTIVE[agent.task_key(store, row['id'])]
            runner.cancel()
            with self.assertRaises(asyncio.CancelledError): await runner
            await asyncio.sleep(0)
            self.assertFalse(accounts._busy.get('launch-account'))
            self.assertNotIn(agent.task_key(store, row['id']), agent.ACTIVE)

    async def test_restore_validates_before_replace_and_removes_old_tasks(self):
        store = agent.TaskStore(); row = task(); store.save(row)
        broken = task('b'*32); broken['sources']['project-1']['category'] = 'invalid'
        with self.assertRaises(ValueError): store.restore([broken], 'replace')
        self.assertIsNotNone(store.get(row['id']))
        incoming = task('c'*32)
        store.restore([incoming], 'replace')
        self.assertIsNone(store.get(row['id']))
        self.assertEqual(store.get(incoming['id'])['status'], 'interrupted')


class EndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.patches = [patch('backend.runtime_paths.ROOT_DATA_DIR', self.root), patch('backend.accounts.ROOT_DATA_DIR', self.root),
                        patch.object(app.state, 'allow_legacy_test_access', False)]
        for p in self.patches: p.start()
        self.client = TestClient(app); self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        for p in reversed(self.patches): p.stop()
        self.temp.cleanup()

    def register(self, name):
        response = self.client.post('/api/auth/register', json={'username':name, 'password':'synthetic-password'})
        self.assertEqual(response.status_code, 200)
        return response.json()['account']['id']

    def test_authentication_and_account_isolation(self):
        self.assertEqual(self.client.get('/api/job-agent/tasks').status_code, 401)
        alice = self.register('AgentAlice')
        with account_scope(alice):
            store = agent.TaskStore(); row = task(); row['status'] = 'completed'; store.save(row)
        self.assertEqual(len(self.client.get('/api/job-agent/tasks').json()['tasks']), 1)
        self.register('AgentBob')
        self.assertEqual(self.client.get('/api/job-agent/tasks').json()['tasks'], [])
        self.assertEqual(self.client.get('/api/job-agent/tasks/'+row['id']).status_code, 404)
        self.assertEqual(self.client.post('/api/job-agent/tasks/'+row['id']+'/resume', json={}).status_code, 404)
        self.assertEqual(self.client.get('/api/job-agent/tasks', headers={'X-PM-Account':alice}).status_code, 409)

    def test_job_extraction_and_configuration_gate(self):
        self.register('AgentInput')
        response = self.client.post('/api/job-agent/extract-jd', files={'file':('岗位.txt',JD.encode())})
        self.assertEqual(response.json()['text'], JD)
        self.assertEqual(self.client.post('/api/job-agent/extract-jd', files={'file':('script.exe', b'no')}).status_code,422)
        self.assertEqual(self.client.post('/api/job-agent/tasks', json={'title':'后端', 'jd':JD}).status_code,400)

    def test_waiting_answer_validation_and_export(self):
        identity = self.register('AgentWait')
        with account_scope(identity):
            row = task(); row['status'] = 'waiting_input'; row['question'] = '请补充真实工作'
            agent.TaskStore().save(row)
        base = '/api/job-agent/tasks/'+row['id']
        self.assertEqual(self.client.post(base+'/continue',json={}).status_code,422)
        self.assertEqual(self.client.post(base+'/resume',json={}).status_code,409)
        exported = self.client.get(base+'/download')
        self.assertEqual(exported.status_code,200)
        self.assertIn('attachment', exported.headers['content-disposition'])
        self.assertEqual(self.client.post(base+'/cancel',json={}).json()['status'],'cancelled')


if __name__ == '__main__': unittest.main()

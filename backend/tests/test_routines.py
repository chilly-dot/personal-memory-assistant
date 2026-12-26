"""Synthetic no-code routine, weekly review, explicit AI handoff and backup acceptance."""
import asyncio,copy,json,tempfile,unittest
from datetime import date,datetime
from pathlib import Path
from unittest.mock import patch,AsyncMock
from uuid import uuid4
from backend.routines import RoutineService,Template,CreateTemplate,Context,Start,TEMPLATES,RUNS,validate_backup,start_assistant,service
from backend.persistence.core_store import CoreStore
from backend.todos import TodoInput,LOCAL_TZ
from backend.goals import GoalService,CreateGoal,GoalInput

DAY=date(2026,12,15)
def ms(day):return int(datetime.fromisoformat(day).replace(tzinfo=LOCAL_TZ).timestamp()*1000)

from backend.tests.plugin_fixtures import installed_features
setUpModule = installed_features('diet')


class RoutineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.service=RoutineService(Path(self.temp.name));self.db=self.service.db
        self.clock=patch('backend.routines.local_now',return_value=datetime(2026,12,15,10,tzinfo=LOCAL_TZ));self.clock.start()
    def tearDown(self):self.clock.stop();self.temp.cleanup()
    def template(self,steps=None):return self.service.save(Template(name='合成日常流程',steps=steps or [{'kind':'agenda'},{'kind':'weekly_review'}]),request_id=uuid4().hex)
    def start(self,t,**kw):
        p=self.service.preview(t['id'],Context(day=DAY));return self.service.start(t['id'],Start(day=DAY,request_id=uuid4().hex,preview_token=p['preview_token'],expected_revision=t['revision'],**kw))
    def test_builtin_read_does_not_create_templates_or_runs(self):
        self.assertEqual(len(self.service.templates()),3);self.assertEqual(self.db.read(TEMPLATES),[]);self.assertEqual(self.db.read(RUNS),[])
    def test_preview_is_read_only_and_local_run_replay_is_once(self):
        t=self.template();p=self.service.preview(t['id'],Context(day=DAY));self.assertFalse(self.db.read(RUNS))
        value=Start(day=DAY,request_id=uuid4().hex,preview_token=p['preview_token'],expected_revision=t['revision'])
        r=self.service.start(t['id'],value);again=self.service.start(t['id'],value)
        self.assertEqual(r['id'],again['id']);self.assertEqual(r['status'],'completed');self.assertEqual(len(self.db.read(RUNS)),1)
        value.day=date(2026,12,14)
        with self.assertRaises(ValueError):self.service.start(t['id'],value)
    def test_builtin_can_run_without_extra_metadata_in_template_schema(self):
        t=self.service.templates()[0];r=self.start(t);self.assertEqual(len(r['steps']),3)
    def test_template_revision_and_changed_read_data_reject_old_preview(self):
        t=self.template();p=self.service.preview(t['id'],Context(day=DAY))
        GoalService(self.db.root).todos.create(TodoInput(title='新事项'))
        with self.assertRaises(ValueError):self.service.start(t['id'],Start(day=DAY,request_id=uuid4().hex,preview_token=p['preview_token'],expected_revision=t['revision']))
        updated=self.service.save(Template(name='新要求',steps=[{'kind':'agenda'}]),t['id'],t['revision'])
        with self.assertRaises(ValueError):self.service.save(Template(name='旧窗口',steps=[{'kind':'agenda'}]),t['id'],t['revision'])
        self.assertEqual(updated['revision'],2)
    def test_template_creation_receipt_and_disabled_template(self):
        key=uuid4().hex;value=Template(name='停用模板',enabled=False,steps=[{'kind':'agenda'}]);t=self.service.save(value,request_id=key)
        self.assertEqual(self.service.save(value,request_id=key)['id'],t['id'])
        with self.assertRaises(ValueError):self.service.preview(t['id'],Context(day=DAY))
        with self.assertRaises(ValueError):self.service.save(Template(name='不同内容',steps=[{'kind':'agenda'}]),request_id=key)
    def test_no_raw_code_step_and_at_most_one_ai_step_last(self):
        bad=[[{'kind':'run_python'}],[{'kind':'assistant','instructions':'先做'},{'kind':'agenda'}],[{'kind':'assistant','instructions':''}],[{'kind':'assistant','instructions':'a'}]*2,[{'kind':'agenda','instructions':'额外指令'}]]
        for steps in bad:
            with self.assertRaises(ValueError):Template(name='错误模板',steps=steps)
    def test_ai_step_is_ready_but_never_launched_by_local_execution(self):
        t=self.template([{'kind':'agenda'},{'kind':'assistant','instructions':'整理今天计划'}])
        with patch('backend.conversation_agent.create',AsyncMock()) as model:
            r=self.start(t);self.service.observe(r['id']);model.assert_not_awaited()
        self.assertEqual(r['status'],'ready');self.assertEqual(r['steps'][-1]['child_task_id'],'')
    def test_weekly_completion_dates_and_current_backlog_are_distinct(self):
        self.db.replace('todos',[{'id':uuid4().hex,'title':'期间已完成','status':'completed','completed_at':ms('2026-12-10')},
            {'id':uuid4().hex,'title':'区间外已完成','status':'completed','completed_at':ms('2026-12-01')},
            {'id':uuid4().hex,'title':'当前未完成','status':'pending','due_at':'2026-12-14'}])
        r=self.service.review(DAY);self.assertEqual(r['completed_todos'],1);self.assertEqual(r['current_pending'],1);self.assertEqual(r['current_overdue'],1)
        old=self.service.review(date(2026,12,1));self.assertEqual(old['completed_todos'],1);self.assertEqual(old['backlog_as_of'],'2026-12-15')
    def test_missing_diet_dates_and_nutrients_are_not_filled_with_zeros(self):
        self.db.replace('diet_entries',[{'id':'one','day':'2026-12-12','status':'active','food':{'source':'manual'},'totals':{'kcal':500}},
            {'id':'unknown','day':'2026-12-12','status':'active','food':{'source':'estimate'},'totals':{'kcal':None}},
            {'id':'deleted','day':'2026-12-13','status':'deleted','food':{'source':'manual'},'totals':{'kcal':1000}}])
        r=self.service.review(DAY);self.assertEqual(r['diet_recorded_days'],1);self.assertEqual(r['confirmed_meals'],2);self.assertEqual(r['nutrition']['kcal_missing'],1);self.assertIsNone(r['nutrition']['protein_g']);self.assertEqual(r['nutrition']['kcal'],500)
        self.assertIsNone(r['measured_weight_change']);self.assertIsNone(self.service.local_result('nutrition',Context(day=DAY))['weight_kg'])
    def test_weight_change_uses_actual_measurements_only(self):
        self.db.replace('diet_weights',[{'id':'2026-12-10','day':'2026-12-10','weight_kg':70.2},{'id':'2026-12-14','day':'2026-12-14','weight_kg':69.7}])
        r=self.service.review(DAY);self.assertEqual(r['measured_weight_change'],-.5);self.assertEqual(len(r['weights']),2)
    def test_goal_scope_validates_ownership_and_not_goal_completion(self):
        g=GoalService(self.db.root).create(CreateGoal(request_id=uuid4().hex,goal=GoalInput(title='本人目标')))
        t=self.template([{'kind':'goals'}]);r=self.service.preview(t['id'],Context(day=DAY,goal_id=g['id']))
        self.assertEqual(r['steps'][0]['result']['items'][0]['status'],'active')
        with self.assertRaises(KeyError):self.service.preview(t['id'],Context(day=DAY,goal_id=uuid4().hex))
    def test_future_day_and_foreign_run_rejected(self):
        t=self.template()
        with self.assertRaises(ValueError):self.service.preview(t['id'],Context(day=date(2999,1,1)))
        with tempfile.TemporaryDirectory() as folder:
            other=RoutineService(Path(folder))
            with self.assertRaises(KeyError):other.required_run(uuid4().hex)
    def test_restore_ai_runs_is_interrupted_and_does_not_replay(self):
        t=self.template([{'kind':'assistant','instructions':'原要求'}]);r=self.start(t)
        restored=validate_backup(json.dumps([r]).encode(),'runs')[0];self.assertTrue(restored['restored']);self.assertEqual(restored['status'],'interrupted')
        self.db.replace(RUNS,[restored])
        with patch('backend.conversation_agent.create',AsyncMock()) as model:self.service.observe(r['id']);model.assert_not_awaited()
    def test_backup_schema_and_duplicate_ids_fail_closed(self):
        t=self.template()
        with self.assertRaises(ValueError):validate_backup(json.dumps([t,t]).encode(),'templates')
        with self.assertRaises(ValueError):self.service.save(Template(name='覆盖内置',steps=[{'kind':'agenda'}]),request_id=self.service.templates()[0]['id'])

    def test_markdown_export_is_readable_and_escapes_recorded_markup(self):
        from backend.routines import markdown_run
        t=self.template([{'kind':'weekly_review'}]);r=self.start(t);text=markdown_run(r)
        self.assertIn('统计期间',text);self.assertIn('无',text);self.assertNotIn('current_pending',text)
        r['template_snapshot']['name']='<script>bad</script>'
        self.assertNotIn('<script>',markdown_run(r))
    def test_failed_snapshot_write_has_no_partial_run(self):
        t=self.template();p=self.service.preview(t['id'],Context(day=DAY));original=CoreStore.replace
        def fail(db,key,rows):
            if key==RUNS:raise OSError('synthetic disk error')
            return original(db,key,rows)
        with patch.object(CoreStore,'replace',fail):
            with self.assertRaises(OSError):self.service.start(t['id'],Start(day=DAY,request_id=uuid4().hex,preview_token=p['preview_token'],expected_revision=1))
        self.assertFalse(self.db.read(RUNS))

class RoutineAiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from backend.runtime_paths import account_scope
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patches=[patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),patch('backend.config.Config.get_llm_cfg',return_value={'api_key':'synthetic-only','base_url':'https://synthetic.invalid/v1','model':'synthetic'}),
            patch('backend.config.Config.get_embed_cfg',return_value={}),patch('backend.ai_governance.controls',return_value={'max_requests':80,'max_tokens':500000,'max_cost':20,'currency':'CNY','input_price':2,'output_price':8,'embedding_price':0})]
        for p in self.patches:p.start()
        self.scope=account_scope('routine-'+uuid4().hex);self.scope.__enter__()
    def tearDown(self):
        self.scope.__exit__(None,None,None)
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def runrow(self):
        t=service.save(Template(name='AI辅助',steps=[{'kind':'agenda'},{'kind':'assistant','instructions':'根据资料整理一项下一步，敏感操作保留确认'}]),request_id=uuid4().hex)
        p=service.preview(t['id'],Context(day=date(2026,12,1)))
        return service.start(t['id'],Start(day=date(2026,12,1),request_id=uuid4().hex,preview_token=p['preview_token'],expected_revision=1))
    async def fake(self,payload,request_id,request_hash,initial_budget,routine_context=None,*,status='completed',outcome='answered'):
        from backend.job_agent import TaskStore
        from backend.agent_start_requests import reserve
        await asyncio.sleep(.01)
        row={'id':uuid4().hex,'kind':'conversation','input':payload.model_dump(mode='json'),'status':status,'created_at':'2026-12-15T10:00:00','events':[],
            'reply':'合成回复','acceptance':{'status':'not_applicable','outcome':outcome},'ai_budget':initial_budget,'routine_context':routine_context,'calls':0,'error':''}
        reserve(TaskStore(),row,request_id,request_hash);return row
    async def test_explicit_ai_start_is_once_even_when_concurrent_and_caps_8(self):
        row=self.runrow()
        with patch('backend.conversation_agent.create',AsyncMock(side_effect=self.fake)) as create:
            results=await asyncio.gather(start_assistant(row['id']),start_assistant(row['id']))
            self.assertEqual(create.await_count,1);budget=create.call_args.kwargs['initial_budget'];self.assertEqual(budget['limits']['max_cost'],8)
            self.assertEqual(results[0]['steps'][-1]['child_task_id'],results[1]['steps'][-1]['child_task_id'])
            self.assertNotIn('当前待办',create.call_args.args[0].text)
            self.assertIn('当前待办',create.call_args.kwargs['routine_context']['read_snapshot'])
    async def test_partial_task_is_not_reported_as_completed(self):
        row=self.runrow()
        async def partial(*args,**kwargs):return await self.fake(*args,**kwargs,outcome='partial')
        with patch('backend.conversation_agent.create',AsyncMock(side_effect=partial)):
            result=await start_assistant(row['id']);self.assertEqual(result['status'],'needs_attention')
    async def test_reserved_start_failure_is_recovered_without_launching_again(self):
        row=self.runrow()
        async def failed(*args,**kwargs):await self.fake(*args,**kwargs,status='created');raise OSError('synthetic lost startup')
        with patch('backend.conversation_agent.create',AsyncMock(side_effect=failed)) as create:
            with self.assertRaises(OSError):await start_assistant(row['id'])
            result=await start_assistant(row['id']);self.assertEqual(create.await_count,1);self.assertEqual(result['status'],'interrupted')
    async def test_read_only_observer_after_unknown_start_never_calls_create(self):
        row=self.runrow();row['steps'][-1]['status']='starting';service.put_run(row)
        with patch('backend.conversation_agent.create',AsyncMock()) as create:
            result=service.observe(row['id']);self.assertEqual(result['status'],'needs_attention');create.assert_not_awaited()
    async def test_restored_run_and_currency_mismatch_do_not_start(self):
        row=self.runrow();row['restored']=True;service.put_run(row)
        with patch('backend.conversation_agent.create',AsyncMock()) as create:
            with self.assertRaises(ValueError):await start_assistant(row['id'])
            row['restored']=False;service.put_run(row)
            with patch('backend.ai_governance.controls',return_value={'currency':'USD'}):
                with self.assertRaises(ValueError):await start_assistant(row['id'])
            create.assert_not_awaited()

    async def test_continue_routine_child_retains_original_budget_and_missing_budget_blocks(self):
        from backend.api import conversation_agent as api
        from backend.tests.test_conversation_agent import task
        from backend.job_agent import TaskStore
        from fastapi import HTTPException
        row=task();row.update(status='paused',question='',budget_locked=True,ai_budget={'id':'original-budget','limits':{'max_cost':8}})
        store=TaskStore();store.save(row)
        with patch.object(api,'launch'):
            result=await api.continue_task(row['id'],api.ContinueInput(answer=''))
            self.assertEqual(result['ai_budget']['id'],'original-budget')
        row.pop('ai_budget');store.save(row)
        with patch.object(api,'launch') as launch:
            with self.assertRaises(HTTPException) as exc:await api.continue_task(row['id'],api.ContinueInput(answer=''))
            self.assertEqual(exc.exception.status_code,409);launch.assert_not_called()

class RoutineApiTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from backend.main import app
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patches=[patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),patch('backend.accounts.ROOT_DATA_DIR',self.root),patch('backend.config.Config.get_llm_cfg',return_value={})]
        for p in self.patches:p.start()
        self.client=TestClient(app);r=self.client.post('/api/auth/register',json={'username':'RoutineSynthetic','password':'synthetic-password'});self.assertEqual(r.status_code,200,r.text)
    def tearDown(self):
        self.client.close()
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def create(self):
        r=self.client.post('/api/routines/templates',json={'request_id':uuid4().hex,'template':{'name':'我的本地流程','steps':[{'kind':'weekly_review'}]}});self.assertEqual(r.status_code,201,r.text);return r.json()
    def runrow(self,t):
        p=self.client.post('/api/routines/templates/'+t['id']+'/preview',json={'day':'2026-12-01'});self.assertEqual(p.status_code,200,p.text)
        r=self.client.post('/api/routines/templates/'+t['id']+'/runs',json={'day':'2026-12-01','request_id':uuid4().hex,'preview_token':p.json()['preview_token'],'expected_revision':1});self.assertEqual(r.status_code,201,r.text);return r.json()
    def test_api_execution_export_and_account_isolation(self):
        t=self.create();r=self.runrow(t);export=self.client.get('/api/routines/runs/'+r['id']+'/export');self.assertEqual(export.status_code,200);self.assertIn('我的本地流程',export.text)
        self.client.post('/api/auth/register',json={'username':'RoutineOther','password':'synthetic-password'})
        self.assertEqual(self.client.get('/api/routines/runs/'+r['id']).status_code,404);self.assertEqual(self.client.get('/api/routines/runs').json()['items'],[])
    def test_backup_templates_and_run_history_roundtrip(self):
        t=self.create();r=self.runrow(t);backup=self.client.post('/api/backup/export',json={'categories':['memory','agents'],'password':'synthetic-backup'});self.assertEqual(backup.status_code,200)
        restored=self.client.post('/api/backup/import',files={'file':('b.zip',backup.content,'application/zip')},data={'categories':json.dumps(['memory','agents']),'mode':'replace','password':'synthetic-backup'})
        self.assertEqual(restored.status_code,200,restored.text)
        templates=self.client.get('/api/routines/templates').json()['items'];self.assertGreater(next(x for x in templates if x['id']==t['id'])['revision'],1)
        self.assertTrue(self.client.get('/api/routines/runs/'+r['id']).json()['restored'])

    def test_automatic_backup_reads_primary_core_and_includes_templates_and_runs(self):
        import zipfile
        from backend.runtime_paths import account_scope
        from backend.api.backup import auto_backup
        t=self.create();r=self.runrow(t)
        account=self.client.get('/api/auth/session').json()['account']['id']
        with account_scope(account):
            from backend.memory.schema import MemoryItem
            from backend.memory import semantic_memory
            from backend.persistence.jsonl_store import JsonlStore
            item=MemoryItem(memory_type='semantic',storage_tier='long',text='只在主数据库里的合成记录')
            JsonlStore.write_all('semantic','long',[item]);semantic_memory._load()
            backup=auto_backup();path=CoreStore().root/'backups'/backup['file']
            with zipfile.ZipFile(path) as archive:
                self.assertIn('只在主数据库里的合成记录',archive.read('memory/memories.semantic.long.jsonl').decode())
                self.assertEqual(json.loads(archive.read('memory/routines.json'))[0]['id'],t['id'])
                self.assertEqual(json.loads(archive.read('agents/routine-runs.json'))[0]['id'],r['id'])


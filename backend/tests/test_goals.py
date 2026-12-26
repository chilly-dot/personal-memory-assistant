"""Synthetic goal evidence/action/backup checks; never use real models or accounts."""
import asyncio,io,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,AsyncMock
from uuid import uuid4
from backend.goals import GoalService,GoalInput,CreateGoal,EditGoal,AcceptAction,COLLECTION,validate_backup
from backend.memory.schema import MemoryItem
from backend.todos import TodoInput,TodoPatch
from backend.persistence.core_store import CoreStore

from backend.tests.plugin_fixtures import installed_features
setUpModule = installed_features('diet', 'career')


class GoalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.service=GoalService(Path(self.temp.name));self.db=self.service.db
    def tearDown(self):self.temp.cleanup()
    def memory(self,text='我正在准备论文初稿',**meta):
        item=MemoryItem(memory_type='semantic',storage_tier='long',text=text,metadata={'title':'论文安排',**meta})
        self.db.replace('semantic.long',[*self.db.read('semantic.long'),item.model_dump(mode='json')]);return item
    def goal(self,**kw):return self.service.create(CreateGoal(request_id=uuid4().hex,goal=GoalInput(title='完成论文初稿',**kw)))
    def linked(self):
        m=self.memory();g=self.goal(links=[{'kind':'memory','id':m.id}]);return m,g,self.service.detail(g['id'])
    def accept(self,g,a,**kw):return AcceptAction(request_id=uuid4().hex,action_id=a['id'],expected_revision=g['revision'],todo=TodoInput(title='核对论文写作安排',**kw))
    def edit(self,g,**kw):
        fields={k:g[k] for k in GoalInput.model_fields};fields.update(kw)
        return self.service.edit(g['id'],EditGoal(expected_revision=g['revision'],goal=GoalInput(**fields)))
    def test_empty_goal_has_no_invented_progress_or_action(self):
        g=self.goal();detail=self.service.detail(g['id']);self.assertIsNone(detail['progress']['ratio']);self.assertFalse(detail['actions']);self.assertEqual(detail['progress']['existing_todos'],0)
    def test_create_same_intent_replays_and_changed_body_rejects(self):
        value=CreateGoal(request_id=uuid4().hex,goal=GoalInput(title='同一目标'))
        first=self.service.create(value);self.assertEqual(self.service.create(value)['id'],first['id'])
        value.goal.title='另一目标'
        with self.assertRaises(ValueError):self.service.create(value)
        self.assertEqual(len(self.service.rows()),1)
    def test_manual_revision_conflict_preserves_new_fields(self):
        g=self.goal();changed=self.edit(g,description='另一窗口修改')
        with self.assertRaises(ValueError):self.edit(g,description='旧窗口覆盖')
        self.assertEqual(self.service.required(g['id'])['description'],'另一窗口修改');self.assertEqual(changed['revision'],2)
    def test_exact_link_no_fuzzy_auto_association(self):
        self.memory();g=self.goal();self.assertEqual(self.service.detail(g['id'])['evidence'],[])
        with self.assertRaises(ValueError):self.goal(links=[{'kind':'memory','id':'other-account'}])
    def test_duplicate_links_rejected(self):
        with self.assertRaises(ValueError):GoalInput(title='目标',links=[{'kind':'todo','id':'x'}]*2)
    def test_unknown_date_and_blank_title_rejected(self):
        for value in ({'title':' '},{'title':'目标','due_on':'2026-02-30'}):
            with self.assertRaises(ValueError):GoalInput(**value)
    def test_conflicting_expired_future_and_preference_sources_not_actions(self):
        for meta in [{'conflicts':[{'status':'pending'}]},{'valid_to':'2000-01-01'},{'valid_from':'2999-01-01'},{'owner':'friend'},{'merged_into':'other'}]:
            m=self.memory(**meta);g=self.goal(links=[{'kind':'memory','id':m.id}]);d=self.service.detail(g['id']);self.assertFalse(d['actions']);self.assertEqual(d['needs_review'],1)
        m=self.memory(preference={'enabled':False})
        with self.assertRaises(ValueError):self.goal(links=[{'kind':'memory','id':m.id}])
    def test_proposal_never_writes_and_accept_is_once(self):
        m,g,d=self.linked();self.assertEqual(len(d['actions']),1);self.assertEqual(self.service.todos.list('all'),[])
        value=self.accept(g,d['actions'][0],priority='high',priority_mode='manual');result=self.service.accept(g['id'],value)
        self.assertTrue(result['created']);self.assertFalse(self.service.accept(g['id'],value)['created']);self.assertEqual(len(self.service.todos.list('all')),1)
        self.assertEqual(result['todo']['priority_mode'],'manual');self.assertEqual(result['goal']['links'][-1]['kind'],'todo')
        self.assertEqual(self.service.detail(g['id'])['actions'],[])
    def test_changed_source_rejects_old_proposal(self):
        m,g,d=self.linked();rows=self.db.read('semantic.long');rows[0]['text']='用户纠正后的新安排';self.db.replace('semantic.long',rows)
        with self.assertRaises(ValueError):self.service.accept(g['id'],self.accept(g,d['actions'][0]))
        self.assertFalse(self.service.todos.list('all'))
    def test_changed_goal_or_paused_goal_rejects_action(self):
        m,g,d=self.linked();self.edit(g,status='paused')
        with self.assertRaises(ValueError):self.service.accept(g['id'],self.accept(g,d['actions'][0]))
        self.assertFalse(self.service.detail(g['id'])['actions'])

    def test_any_link_needing_review_blocks_actions_and_other_source_changes_invalidate(self):
        m=self.memory();other=self.memory('我正在完善项目资料')
        g=self.goal(links=[{'kind':'memory','id':m.id},{'kind':'memory','id':other.id}]);d=self.service.detail(g['id'])
        rows=self.db.read('semantic.long');rows[1]['text']='已改变的另一条资料';self.db.replace('semantic.long',rows)
        with self.assertRaises(ValueError):self.service.accept(g['id'],self.accept(g,d['actions'][0]))
        rows[1]['metadata']['conflicts']=[{'status':'pending'}];self.db.replace('semantic.long',rows)
        self.assertFalse(self.service.detail(g['id'])['actions'])
    def test_action_changed_body_and_deleted_todo_do_not_replay(self):
        m,g,d=self.linked();value=self.accept(g,d['actions'][0]);result=self.service.accept(g['id'],value)
        changed=value.model_copy(deep=True);changed.todo.title='其他内容'
        with self.assertRaises(ValueError):self.service.accept(g['id'],changed)
        self.service.todos.delete(result['todo']['id'])
        with self.assertRaises(ValueError):self.service.accept(g['id'],value)
        self.assertFalse(self.service.todos.list('all'))
    def test_failure_after_todo_insert_rolls_back_link_and_receipt(self):
        m,g,d=self.linked();original=CoreStore.replace
        def fail(db,collection,rows):
            if collection==COLLECTION:raise OSError('synthetic disk error')
            return original(db,collection,rows)
        with patch.object(CoreStore,'replace',fail):
            with self.assertRaises(OSError):self.service.accept(g['id'],self.accept(g,d['actions'][0]))
        self.assertFalse(self.service.todos.list('all'));self.assertEqual(self.service.required(g['id'])['revision'],1);self.assertEqual(self.service.required(g['id'])['receipts'],{})
    def test_completed_todos_do_not_complete_goal_and_missing_not_zero(self):
        t=self.service.todos.create(TodoInput(title='真实任务'));g=self.goal(links=[{'kind':'todo','id':t.id}])
        self.service.todos.complete(t.id);d=self.service.detail(g['id']);self.assertEqual(d['progress']['ratio'],1);self.assertEqual(d['goal']['status'],'active')
        self.service.todos.delete(t.id);d=self.service.detail(g['id']);self.assertEqual(d['progress']['missing_todos'],1);self.assertIsNone(d['progress']['ratio'])
    def test_diet_counts_only_confirmed_and_preserves_unknown_nutrients(self):
        self.db.replace('diet_entries',[{'id':'one','day':'2026-12-01','status':'active','food':{'source':'manual'},'totals':{'kcal':500}}, {'id':'deleted','day':'2026-12-01','status':'deleted','food':{'source':'manual'},'totals':{'kcal':900}}])
        g=self.goal(domain='fitness',links=[{'kind':'diet_day','id':'2026-12-01'}]);s=self.service.detail(g['id'])['evidence'][0]
        self.assertEqual(s['facts']['entries'],1);self.assertEqual(s['facts']['totals']['kcal'],500);self.assertIsNone(s['facts']['totals']['protein_g']);self.assertIsNone(s['facts']['weight_kg'])
        self.assertIn('不代表完整摄入',s['quote'])
    def test_career_preparation_is_not_application_or_offer(self):
        from backend import career,job_agent
        row=career.new_job({'title':'AI应用工程师'});job_agent.TaskStore(self.db.root/'agents'/'tasks.sqlite3').save(row)
        g=self.goal(domain='career',links=[{'kind':'career','id':row['id']}]);s=self.service.detail(g['id'])['evidence'][0]
        self.assertEqual(s['facts']['preparation_status'],'saved');self.assertIn('不代表已投递或已录用',s['quote']);self.assertFalse(self.service.detail(g['id'])['actions'])
    def test_service_roots_isolate_goal_and_sources(self):
        m,g,d=self.linked()
        with tempfile.TemporaryDirectory() as folder:
            other=GoalService(Path(folder));self.assertEqual(other.rows(),[])
            with self.assertRaises(KeyError):other.detail(g['id'])
            with self.assertRaises(ValueError):other.create(CreateGoal(request_id=uuid4().hex,goal=GoalInput(title='跨账号',links=[{'kind':'memory','id':m.id}])))
    def test_candidate_search_is_bounded_and_read_only(self):
        rows=[MemoryItem(memory_type='semantic',storage_tier='long',text='论文原文'+str(i)).model_dump(mode='json') for i in range(60)];self.db.replace('semantic.long',rows);g=self.goal()
        result=self.service.candidates(g['id'],'memory','论文');self.assertEqual(len(result['items']),50);self.assertTrue(result['has_more']);self.assertFalse(self.service.required(g['id'])['links'])
    def test_backup_validation_rejects_duplicate_or_malformed_goal(self):
        g=self.goal();self.assertEqual(validate_backup(json.dumps([g]).encode())[0]['id'],g['id'])
        with self.assertRaises(ValueError):validate_backup(json.dumps([g,g]).encode())


class GoalApiTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from backend.main import app
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patches=[patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),patch('backend.accounts.ROOT_DATA_DIR',self.root),patch('backend.llm.client.llm_client.embed',AsyncMock(return_value=(None,0))),patch('backend.config.Config.get_llm_cfg',return_value={})]
        for p in self.patches:p.start()
        self.client=TestClient(app);response=self.client.post('/api/auth/register',json={'username':'GoalsSynthetic','password':'synthetic-password'});self.assertEqual(response.status_code,200,response.text);self.identity=response.json()['account']['id']
    def tearDown(self):
        self.client.close()
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def create(self):return self.client.post('/api/goals',json={'request_id':uuid4().hex,'goal':{'title':'合成目标'}}).json()
    def test_http_crud_conflict_and_account_isolation(self):
        g=self.create();self.assertEqual(len(self.client.get('/api/goals').json()['items']),1)
        request={'expected_revision':1,'goal':{'title':'已修改','status':'paused'}}
        self.assertEqual(self.client.put('/api/goals/'+g['id'],json=request).status_code,200);self.assertEqual(self.client.put('/api/goals/'+g['id'],json=request).status_code,409)
        self.client.post('/api/auth/register',json={'username':'GoalsOther','password':'synthetic-password'})
        self.assertFalse(self.client.get('/api/goals').json()['items']);self.assertEqual(self.client.get('/api/goals/'+g['id']).status_code,404)
    def test_backup_roundtrip_and_restore_advances_editor_revision(self):
        g=self.create();backup=self.client.post('/api/backup/export',json={'categories':['memory'],'password':'synthetic-backup'});self.assertEqual(backup.status_code,200)
        self.client.put('/api/goals/'+g['id'],json={'expected_revision':1,'goal':{'title':'备份后的修改'}})
        result=self.client.post('/api/backup/import',files={'file':('b.zip',backup.content,'application/zip')},data={'categories':json.dumps(['memory']),'mode':'replace','password':'synthetic-backup'})
        self.assertEqual(result.status_code,200,result.text);row=self.client.get('/api/goals/'+g['id']).json()['goal'];self.assertEqual(row['title'],g['title']);self.assertGreater(row['revision'],2)
    def test_registered_read_tools_share_the_real_goal_service(self):
        from backend import conversation_agent as agent
        from backend.runtime_paths import account_scope
        g=self.create()
        with account_scope(self.identity):
            result=asyncio.run(agent.execute({'id':'synthetic'},'read_goal',{'item_id':g['id']}));self.assertEqual(result['goal']['id'],g['id']);self.assertIn('目标完成',result['instruction'])
            self.assertEqual(agent.TOOLS.get('list_goals').permission,'read')

    def test_goal_tool_registers_citable_current_sources_and_stays_out_of_team_tools(self):
        from backend import conversation_agent as agent
        from backend.runtime_paths import account_scope
        g=self.create();m=self.client.post('/api/memory/entry',json={'text':'我正在准备项目阶段验收','category':'other'}).json()
        self.client.put('/api/goals/'+g['id'],json={'expected_revision':g['revision'],'goal':{'title':g['title'],'links':[{'kind':'memory','id':m['id']}]}})
        with account_scope(self.identity):
            task={'id':'synthetic','sources':{}};result=asyncio.run(agent.execute(task,'read_goal',{'item_id':g['id']}))
            self.assertIn(result['evidence'][0]['source_id'],task['sources'])
            names={r['function']['name'] for r in agent.native_tools({'input':{'team_space':'a'*32}})}
            self.assertNotIn('read_goal',names);self.assertNotIn('list_goals',names)

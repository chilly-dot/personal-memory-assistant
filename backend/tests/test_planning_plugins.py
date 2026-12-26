"""Isolated accounts, meetings, milestones and relationship paths. No live model or personal data."""
import asyncio
from uuid import uuid4
import unittest
from unittest.mock import patch

from backend import plugins
from backend.runtime_paths import account_scope
from backend.tests import test_mobile_workspace as fixture



class PlanningPlugins(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown, self)
        self.install(self.account)

    def install(self,account):
        with account_scope(account):
            states = {}
            for pid in ('minutes','roadmap','atlas'):
                root = plugins.package_root(pid)
                root.mkdir(parents=True,exist_ok=True)
                (root/'view.html').write_text('<section></section>',encoding='utf-8')
                states[pid] = dict(enabled=False,sha256=plugins.CATALOG[pid]['sha256'])
            plugins.save(states)
        for pid in states:
            self.enable(pid)


    def enable(self,pid,agent=False,sources=()):
        self.pc.put('/api/plugins/'+pid,json=dict(enabled=True,permissions=plugins.OFFICIAL[pid][2],agent=agent,sources=list(sources))).raise_for_status()

    def meeting(self):
        info = dict(day='2026-12-31',title='合成年会')
        text = '合成简报。决议：延期发布。行动项：小林负责明天 15:00 提交报告。小田负责后天整理记录。行动项：取消提交。'
        draft = self.pc.post('/api/minutes/preview',json=dict(info,text=text)).json()
        self.assertEqual(self.pc.get('/api/minutes').json()['total'],0)
        self.assertEqual(len(draft['actions']),2)
        self.assertEqual(draft['actions'][0]['owner'],'小林')
        self.assertEqual(draft['actions'][0]['due_at'],'2027-01-01T15:00')
        self.assertEqual(draft.pop('omitted'),0)
        body = dict(info,id=uuid4().hex,**draft)
        result = self.pc.post('/api/minutes',json=body)
        result.raise_for_status()
        self.assertEqual(result.json(),self.pc.post('/api/minutes',json=body).json())
        self.assertNotIn('text',result.json())
        return body['id']

    def goal(self,links=None):
        goal = dict(title='合成项目',due_on='2027-05-01',links=links or [])
        r=self.pc.post('/api/goals',json=dict(request_id=uuid4().hex,goal=goal))
        r.raise_for_status()
        return r.json()['id']

    def test_review_and_confirm(self):
        mid = self.meeting()
        path = '/api/minutes/'+mid+'/todos'
        body = dict(revision=1,selected=[0],confirmed=True)
        self.assertEqual(self.pc.post(path,json=dict(body,confirmed=False)).status_code,422)
        self.assertEqual(self.pc.post(path,json=dict(body,selected=[0,9])).status_code,409)
        self.assertEqual(self.pc.post(path,json=body).json()['created'],1)
        self.assertEqual(self.pc.post(path,json=body).status_code,409)
        row = self.pc.get('/api/minutes?q=小林').json()['items'][0]
        self.assertEqual(row['states'],{'0':'pending'})
        self.pc.post('/api/todos/'+row['links']['0']+'/complete').raise_for_status()
        self.assertEqual(self.pc.get('/api/minutes').json()['items'][0]['states']['0'],'completed')
        self.pc.post('/api/minutes/'+mid+'/archive',json=dict(revision=2,archived=True)).raise_for_status()
        self.assertEqual(self.pc.get('/api/minutes').json()['total'],0)
        self.assertEqual(self.pc.post(path,json=dict(body,revision=3,selected=[1])).status_code,409)

    def test_milestones(self):
        gid = self.goal()
        path = '/api/roadmap/'+gid+'/milestones'
        body = dict(revision=1,confirmed=True,stages=[dict(title='调研',due_on='2026-01-10'),dict(title='汇报',due_on='2027-04-01')])
        self.assertEqual(self.pc.post(path,json=dict(body,stages=body['stages'][::-1])).status_code,422)
        self.assertEqual(self.pc.post(path,json=dict(body,stages=[dict(title='迟交',due_on='2027-05-02')])).status_code,422)
        with patch('backend.goals.GoalService.edit',side_effect=ValueError('synthetic')):
            self.assertEqual(self.pc.post(path,json=body).status_code,409)
        self.assertEqual(self.pc.get('/api/todos/stats').json()['pending'],0)
        self.assertEqual(self.pc.post(path,json=body).json()['created'],2)
        self.assertEqual(self.pc.post(path,json=body).status_code,409)
        r = self.pc.get('/api/roadmap?q=调研').json()['items'][0]
        self.assertEqual(len(r['steps']),2)
        self.pc.post('/api/todos/'+r['steps'][0]['id']+'/complete').raise_for_status()
        self.assertEqual(self.pc.get('/api/roadmap').json()['items'][0]['done'],1)
        self.assertEqual(self.pc.get('/api/goals/'+gid).json()['progress']['completed_todos'],1)

    def test_graph_consent(self):
        mid=self.meeting()
        self.pc.post('/api/minutes/'+mid+'/todos',json=dict(revision=1,confirmed=True,selected=[0])).raise_for_status()
        tid=self.pc.get('/api/minutes').json()['items'][0]['links']['0']
        gid=self.goal([dict(kind='todo',id=tid)])
        def graph():
            return self.pc.get('/api/atlas',params=dict(focus='c:'+mid,target='g:'+gid)).json()
        self.assertNotIn('合成年会',str(graph()))
        self.enable('atlas',sources=['minutes'])
        result=graph()
        self.assertEqual([n['kind'] for n in result['path']],['会议','待办','目标'])
        self.assertNotIn('合成简报',str(result))
        self.pc.put('/api/plugins/minutes',json={'enabled':False}).raise_for_status()
        self.assertNotIn('合成年会',str(graph()))
        self.enable('minutes')
        self.assertFalse(graph()['totals']['meetings'])

    def test_aggregate_tools_and_isolation(self):
        from backend.conversation_agent import TOOLS
        self.meeting()
        self.goal()
        names=['minutes_counts','atlas_counts','roadmap_progress']
        self.assertTrue(set(names).isdisjoint(self.pc.get('/api/conversation-agent/capabilities').json()['tools']))
        for pid in ('minutes','atlas','roadmap'):
            self.enable(pid,agent=True)
        self.assertTrue(set(names).issubset(self.pc.get('/api/conversation-agent/capabilities').json()['tools']))
        with account_scope(self.account):
            for name in names:
                output=asyncio.run(TOOLS.dispatch({'id':'synthetic','input':{}},name,{}))
                self.assertNotIn('合成',str(output))
        user=self.pc.post('/api/auth/register',json=dict(username='OtherPlan',password='test-other-user')).json()
        self.assertEqual(self.pc.get('/api/minutes').status_code,403)
        self.install(user['account']['id'])
        for pid in ('minutes','atlas','roadmap'):
            self.assertEqual(self.pc.get('/api/'+pid).json()['total'],0)

    def test_backup(self):
        self.meeting()
        data=dict(categories=['minutes'],password='private-test-pass')
        self.assertEqual(self.pc.post('/api/backup/export',json=dict(data,archive_format='compatible')).status_code,400)
        result=self.pc.post('/api/backup/export',json=data)
        result.raise_for_status()
        self.assertNotIn('合成简报'.encode(),result.content)
        files={'file':('export.zip',result.content)}
        form=dict(password=data['password'],categories='["minutes"]',mode='replace')
        self.pc.post('/api/backup/import',files=files,data=form).raise_for_status()
        restored=self.pc.get('/api/minutes').json()['items'][0]
        self.assertGreater(restored['revision'],1)
        self.assertEqual(restored['summary'],'合成简报。行动项：取消提交')
        self.assertEqual(len(restored['actions']),2)

    def test_large_cross_goal_snapshot(self):
        from backend.persistence.core_store import CoreStore
        from backend.goals import COLLECTION
        with account_scope(self.account):
            db=CoreStore()
            db.replace(COLLECTION,[dict(id=uuid4().hex,title='合成目标',description='',status='active',
                domain='work',due_on=None,revision=1,updated_at=1,
                links=[dict(kind='todo',id=uuid4().hex) for _ in range(80)]) for _ in range(3)])
        result=self.pc.get('/api/roadmap')
        result.raise_for_status()
        self.assertEqual(sum(r['missing'] for r in result.json()['items']),240)

    def test_shared_tag_path_and_excluded_memories(self):
        from backend.persistence.core_store import CoreStore
        rows=[dict(id=uuid4().hex,text='合成记录',memory_type='semantic',storage_tier='long',tags=['验收'],metadata=m) for m in
              ({},{},{'preference':True},{'archived':True},{'merged_into':'old'})]
        with account_scope(self.account):
            CoreStore().replace('semantic.long',rows)
        data=self.pc.get('/api/atlas',params=dict(focus='m:'+rows[0]['id'],target='m:'+rows[1]['id'])).json()
        self.assertEqual(data['total'],3)
        self.assertEqual([n['kind'] for n in data['path']],['记忆','标签','记忆'])

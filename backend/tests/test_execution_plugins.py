"""Isolated accounts, daily priorities, focus sessions and templates. No live model or personal data."""
import asyncio
from datetime import timedelta
from backend.todos import local_now, todo_store
from backend.persistence.core_store import CoreStore
from uuid import uuid4
import unittest
from unittest.mock import patch

from backend import plugins
from backend.runtime_paths import account_scope
from backend.tests import test_mobile_workspace as fixture



class ExecutionPlugins(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown, self)
        self.install(self.account)

    def install(self,account):
        with account_scope(account):
            states = {}
            for pid in ('priorities','focus','playbooks'):
                root = plugins.package_root(pid)
                root.mkdir(parents=True,exist_ok=True)
                (root/'view.html').write_text('<section></section>',encoding='utf-8')
                states[pid] = dict(enabled=False,sha256=plugins.CATALOG[pid]['sha256'])
            plugins.save(states)
        for pid in states:
            self.enable(pid)


    def enable(self,pid,agent=False,sources=()):
        self.pc.put('/api/plugins/'+pid,json=dict(enabled=True,permissions=plugins.OFFICIAL[pid][2],agent=agent,sources=list(sources))).raise_for_status()


    def day(self,delta=0):
        return str(local_now().date()+timedelta(days=delta))


    def template(self):
        row=dict(id=uuid4().hex,title='合成流程',revision=0,steps=[
            dict(title='准备原稿',offset=0),dict(title='完成交付',offset=3)])
        r=self.pc.post('/api/playbooks',json=row)
        r.raise_for_status()
        return r.json()

    def todo(self,name):
        with account_scope(self.account):
            from backend.todos import TodoInput
            return todo_store.create(TodoInput(title=name))

    def test_preview_duplicates_and_stale(self):
        row=self.template()
        path='/api/playbooks/'+row['id']
        body=dict(day='2028-02-28',revision=1)
        dates=self.pc.post(path+'/preview',json=body).json()['items']
        self.assertEqual([r['due_at'] for r in dates],['2028-02-28','2028-03-02'])
        self.assertEqual(self.pc.get('/api/todos/stats').json()['pending'],0)
        self.assertEqual(self.pc.post(path+'/apply',json=body).status_code,422)
        body['confirmed']=True
        self.assertEqual(self.pc.post(path+'/apply',json=body).json()['created'],2)
        self.assertEqual(self.pc.post(path+'/apply',json=body).status_code,409)
        self.pc.post(path+'/archive',json=dict(archived=True,revision=1)).raise_for_status()
        self.assertEqual(self.pc.post(path+'/apply',json=dict(body,day='2028-04-01')).status_code,409)
        self.assertEqual(self.pc.get('/api/todos/stats').json()['pending'],2)
        self.assertEqual(self.pc.get('/api/playbooks?archived=true').json()['total'],1)

    def test_plan_order_limits_and_completion(self):
        tasks=[self.todo('任务'+str(i)) for i in range(4)]
        ids=[t.id for t in tasks]
        plan=dict(id=self.day(),ids=ids,revision=0)
        post=lambda **patch:self.pc.post('/api/priorities',json=dict(plan,**patch))
        self.assertEqual(post().status_code,422)
        self.assertEqual(post(ids=[ids[0]]*2).status_code,422)
        self.assertEqual(post(ids=[uuid4().hex]).status_code,409)
        self.assertEqual(post(ids=ids[:1],id=self.day(-1)).status_code,409)
        post(ids=ids[:3]).raise_for_status()
        self.assertEqual(post(ids=ids[:1]).status_code,409)
        post(ids=ids[:2][::-1],revision=1).raise_for_status()
        data=self.pc.get('/api/priorities').json()
        self.assertEqual([t['id'] for t in data['chosen']],ids[:2][::-1])
        self.assertEqual(data['total'],2)
        complete=dict(day=self.day(),revision=2,confirmed=True,task_revision=tasks[0].revision)
        self.assertEqual(self.pc.post('/api/priorities/'+ids[2]+'/complete',json=complete).status_code,409)
        self.pc.post('/api/priorities/'+ids[0]+'/complete',json=complete).raise_for_status()
        self.assertEqual(self.pc.get('/api/priorities').json()['totals']['completed'],1)
        self.assertEqual(self.pc.get('/api/todos/stats').json()['pending'],3)

    def test_yesterday_not_automatically_added(self):
        t=self.todo('未完成')
        from backend.api.priorities import BOOK
        with account_scope(self.account):
            CoreStore().replace(BOOK,[dict(id=self.day(-1),ids=[t.id],revision=1)])
        result=self.pc.get('/api/priorities').json()
        self.assertEqual(result['chosen'],[])
        self.assertTrue(result['items'][0]['yesterday'])

    def test_timer_pause_resume_reload_and_duplicate(self):
        task=self.todo('合成事项')
        now=int(local_now().timestamp()*1000)
        start=dict(id=uuid4().hex,minutes=1,todo_id=task.id,title='伪造的标题')
        action=dict(id=start['id'],action='pause',revision=1)
        with patch('backend.api.focus.timestamp',return_value=now) as clock:
            r=self.pc.post('/api/focus/start',json=start).json()
            self.assertEqual(r['title'],task.title)
            self.assertEqual(self.pc.post('/api/focus/start',json=dict(start,minutes=2)).status_code,409)
            self.assertEqual(self.pc.post('/api/focus/start',json=dict(start,id=uuid4().hex)).status_code,409)
            clock.return_value+=25000
            self.assertEqual(self.pc.post('/api/focus/control',json=action).json()['remaining'],35000)
            self.assertEqual(self.pc.post('/api/focus/control',json=action).status_code,409)
            clock.return_value+=200000
            self.assertEqual(self.pc.get('/api/focus').json()['active']['remaining'],35000)
            self.pc.post('/api/focus/control',json=dict(action,revision=2,action='resume')).raise_for_status()
            clock.return_value+=35000
            for _ in range(2):
                data=self.pc.get('/api/focus').json()
                self.assertIsNone(data['active'])
                self.assertEqual(data['total'],1)
                self.assertEqual(data['items'][0]['minutes'],1)
        self.assertEqual(self.pc.get('/api/todos/stats').json()['pending'],1)

    def test_cancel_and_disabled(self):
        start=dict(id=uuid4().hex,title='合成专注',minutes=25)
        self.assertEqual(self.pc.post('/api/focus/start',json=dict(start,minutes=0)).status_code,422)
        self.pc.post('/api/focus/start',json=start).raise_for_status()
        self.pc.post('/api/focus/control',json=dict(id=start['id'],revision=1,action='cancel')).raise_for_status()
        self.assertEqual(self.pc.get('/api/focus').json()['total'],0)
        self.pc.put('/api/plugins/focus',json=dict(enabled=False)).raise_for_status()
        self.assertEqual(self.pc.post('/api/focus/start',json=start).status_code,403)

    def test_sidebar_permissions_and_isolation(self):
        from backend.conversation_agent import TOOLS
        self.template()
        task=self.todo('合成私密标题')
        self.pc.post('/api/priorities',json=dict(id=self.day(),ids=[task.id],revision=0)).raise_for_status()
        self.enable('priorities',agent=True)
        self.pc.put('/api/plugins/priorities/sidebar',json={'hidden':True}).raise_for_status()
        row=next(p for p in self.pc.get('/api/plugins').json()['plugins'] if p['id']=='priorities')
        self.assertTrue(row['agent'] and row['enabled'] and row['hidden'])
        self.assertEqual(self.pc.put('/api/plugins/focus/sidebar',json={'hidden':True,'agent':True}).status_code,422)
        self.assertEqual(self.pc.get('/api/priorities').json()['totals']['selected'],1)
        self.enable('focus',agent=True)
        self.enable('playbooks',agent=True)
        names=['priorities_counts','playbooks_counts','focus_counts']
        self.assertTrue(set(names).issubset(self.pc.get('/api/conversation-agent/capabilities').json()['tools']))
        with account_scope(self.account):
            for name in names:
                result=asyncio.run(TOOLS.dispatch({'id':'synthetic','input':{}},name,{}))
                self.assertNotIn('合成',str(result))
        other=self.pc.post('/api/auth/register',json=dict(username='OtherExec',password='other-test-user')).json()
        self.install(other['account']['id'])
        self.assertEqual(self.pc.get('/api/focus/task/'+task.id).status_code,404)
        self.assertEqual(self.pc.get('/api/playbooks').json()['total'],0)
        self.assertEqual(self.pc.get('/api/priorities').json()['chosen'],[])
        self.assertFalse(any(p['hidden'] for p in self.pc.get('/api/plugins').json()['plugins']))

    def test_encrypted_backup(self):
        import json
        row=self.template()
        task=self.todo('合成任务')
        self.pc.post('/api/priorities',json=dict(id=self.day(),ids=[task.id],revision=0)).raise_for_status()
        self.pc.post('/api/focus/start',json=dict(id=uuid4().hex,title='历史专注',minutes=1)).raise_for_status()
        with patch('backend.api.focus.timestamp',return_value=int(local_now().timestamp()*1000)+65000):
            self.assertEqual(self.pc.get('/api/focus').json()['total'],1)
        data=dict(categories=['priorities','focus','playbooks'],password='qa-private-pass')
        self.assertEqual(self.pc.post('/api/backup/export',json=dict(data,archive_format='compatible')).status_code,400)
        backup=self.pc.post('/api/backup/export',json=data)
        backup.raise_for_status()
        self.assertNotIn('合成流程'.encode(),backup.content)
        self.pc.post('/api/playbooks/'+row['id']+'/archive',json=dict(archived=True,revision=1)).raise_for_status()
        self.pc.post('/api/priorities',json=dict(id=self.day(),ids=[],revision=1)).raise_for_status()
        form=dict(password=data['password'],categories=json.dumps(data['categories']),mode='replace')
        self.pc.post('/api/backup/import',files={'file':('qa.zip',backup.content)},data=form).raise_for_status()
        self.assertEqual(self.pc.get('/api/playbooks').json()['total'],1)
        self.assertEqual(self.pc.get('/api/priorities').json()['chosen'][0]['id'],task.id)
        self.assertEqual(self.pc.get('/api/focus').json()['total'],1)

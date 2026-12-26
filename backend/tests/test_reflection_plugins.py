"""Isolated accounts, private reflections, renewals and timeline. No live model or personal data."""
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



class ReflectionPlugins(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown, self)
        self.install(self.account)

    def install(self,account):
        with account_scope(account):
            states = {}
            for pid in ('journal','expiry','timeline'):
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

    def entry(self,delta=0):
        return dict(id=self.day(delta),title='合成小结',wins='私有正文',challenge='未决事项',
                    next_step='准备提纲',revision=0)

    def reminder(self,delta=14):
        return dict(request_id=uuid4().hex,title='合成服务',kind='订阅',day=self.day(delta),advance=7,confirmed=True)

    def test_edit_archive_streak(self):
        row=self.entry()
        self.assertEqual(self.pc.post('/api/journal',json=self.entry(1)).status_code,422)
        for delta in (0,-1,-3):
            self.pc.post('/api/journal',json=self.entry(delta)).raise_for_status()
        self.assertEqual(self.pc.get('/api/journal').json()['totals']['streak'],2)
        self.assertEqual(self.pc.post('/api/journal',json=row).status_code,409)
        self.pc.post('/api/journal',json=dict(row,revision=1,wins='补充')).raise_for_status()
        path='/api/journal/'+self.day()+'/archive'
        self.assertEqual(self.pc.post(path,json=dict(revision=1,archived=True)).status_code,409)
        self.pc.post(path,json=dict(revision=2,archived=True)).raise_for_status()
        self.assertEqual(self.pc.get('/api/journal?q=补充').json()['total'],0)
        self.assertEqual(self.pc.get('/api/journal?archived=true').json()['total'],1)
        self.pc.post(path,json=dict(revision=3,archived=False)).raise_for_status()

    def test_private_task_and_replay(self):
        self.pc.post('/api/journal',json=self.entry()).raise_for_status()
        path='/api/journal/'+self.day()+'/todo'
        body=dict(confirmed=True,revision=1,due_on=self.day(1))
        self.assertEqual(self.pc.post(path,json=dict(body,confirmed=False)).status_code,422)
        result=self.pc.post(path,json=body)
        result.raise_for_status()
        self.assertEqual(self.pc.post(path,json=body).status_code,409)
        with account_scope(self.account):
            tasks=todo_store.list('all')
            self.assertEqual(len(tasks),1)
            self.assertEqual(tasks[0].title,'准备提纲')
            self.assertNotIn('私有正文',str(tasks))
            self.assertNotIn('合成小结',str(tasks))
        self.pc.post('/api/todos/'+result.json()['id']+'/complete').raise_for_status()
        self.assertEqual(self.pc.get('/api/journal').json()['items'][0]['state'],'completed')
        self.assertEqual(self.pc.get('/api/timeline?kind=todo').json()['total'],1)

    def test_date_semantics_and_consent(self):
        self.pc.post('/api/journal',json=self.entry()).raise_for_status()
        self.assertEqual(self.pc.get('/api/timeline').json()['total'],0)
        self.enable('timeline',sources=['journal'])
        result=self.pc.get('/api/timeline').json()
        self.assertEqual(result['items'][0]['title'],'合成小结')
        self.assertNotIn('私有正文',str(result))
        self.assertEqual(self.pc.get('/api/timeline?q=未决事项').json()['total'],0)
        self.pc.put('/api/plugins/journal',json={'enabled':False}).raise_for_status()
        self.enable('journal')
        self.assertEqual(self.pc.get('/api/timeline').json()['total'],0)
        with account_scope(self.account):
            CoreStore().replace('semantic.long',[dict(id=uuid4().hex,text='合成记忆',memory_type='semantic',
                storage_tier='long',event_time=event,tags=['项目'],metadata=meta,created_at=1704038400000)
                for event,meta in [('2020年2月29日',{}),('2021年春季',{}),('2021年春季',{'archived':True})]])
        r=self.pc.get('/api/timeline?q=项目').json()
        self.assertEqual([(e['day'],e['label']) for e in r['items']],[('2024-01-01','记录日期'),('2020-02-29','发生日期')])
        self.assertEqual(self.pc.get('/api/timeline?month=2020-02').json()['total'],1)
        self.assertEqual(self.pc.get('/api/timeline?month=2020-13').status_code,422)

    def test_reminder_and_renewal(self):
        req=self.reminder()
        self.assertEqual(self.pc.post('/api/expiry',json=self.reminder(2)).status_code,422)
        first=self.pc.post('/api/expiry',json=req).json()['id']
        self.assertEqual(self.pc.post('/api/expiry',json=req).json()['id'],first)
        self.assertEqual(self.pc.post('/api/expiry',json=self.reminder()).status_code,409)
        items=self.pc.get('/api/expiry?status=soon').json()['items']
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]['advance_at'],self.day(7))
        with account_scope(self.account):
            from backend.todo_alarms import scheduled
            events=list(scheduled(todo_store.get(first),local_now().replace(hour=10)+timedelta(days=7)))
            self.assertEqual(len(events),1)
            self.assertEqual(events[0]['at'],self.day(7))
        next_period=dict(self.reminder(90),revision=1)
        path='/api/expiry/'+first+'/renew'
        self.assertEqual(self.pc.post(path,json=dict(next_period,day=self.day(8))).status_code,422)
        with patch('backend.todos.TodoStore.create',side_effect=RuntimeError('simulate write failure')):
            self.assertEqual(self.pc.post(path,json=next_period).status_code,500)
        self.assertEqual(self.pc.get('/api/expiry').json()['total'],1)
        second=self.pc.post(path,json=next_period).json()['id']
        self.assertEqual(self.pc.post(path,json=next_period).json()['id'],second)
        self.assertEqual(self.pc.get('/api/expiry?status=done').json()['total'],1)
        self.assertEqual(self.pc.get('/api/expiry?status=soon').json()['total'],0)
        self.pc.post('/api/expiry/'+second+'/complete',json=dict(revision=1,confirmed=True)).raise_for_status()
        self.assertEqual(self.pc.get('/api/expiry?status=done').json()['total'],2)

    def test_account_and_tool_boundaries(self):
        from backend.conversation_agent import TOOLS
        self.pc.post('/api/journal',json=self.entry()).raise_for_status()
        first=self.pc.post('/api/expiry',json=self.reminder()).json()['id']
        names=['timeline_counts','expiry_counts','journal_counts']
        self.assertTrue(set(names).isdisjoint(self.pc.get('/api/conversation-agent/capabilities').json()['tools']))
        for pid in ('expiry','journal','timeline'):
            self.enable(pid,agent=True)
        self.assertTrue(set(names).issubset(self.pc.get('/api/conversation-agent/capabilities').json()['tools']))
        with account_scope(self.account):
            for name in names:
                output=asyncio.run(TOOLS.dispatch({'id':'synthetic','input':{}},name,{}))
                self.assertNotIn('合成',str(output))
                self.assertNotIn('私有正文',str(output))
        other=self.pc.post('/api/auth/register',json=dict(username='OtherReflect',password='other-test-user')).json()
        self.assertEqual(self.pc.get('/api/journal').status_code,403)
        self.install(other['account']['id'])
        for name in ('expiry','journal','timeline'):
            self.assertEqual(self.pc.get('/api/'+name).json()['total'],0)
        self.assertEqual(self.pc.post('/api/expiry/'+first+'/complete',json=dict(confirmed=True,revision=1)).status_code,404)

    def test_journal_encrypted_backup(self):
        self.pc.post('/api/journal',json=self.entry()).raise_for_status()
        data=dict(categories=['journal'],password='private-test-pass')
        self.assertEqual(self.pc.post('/api/backup/export',json=dict(data,archive_format='compatible')).status_code,400)
        result=self.pc.post('/api/backup/export',json=data)
        result.raise_for_status()
        self.assertNotIn('私有正文'.encode(),result.content)
        self.pc.post('/api/journal',json=dict(self.entry(),revision=1,wins='修改后')).raise_for_status()
        files={'file':('export.zip',result.content)}
        form=dict(password=data['password'],categories='["journal"]',mode='replace')
        self.pc.post('/api/backup/import',files=files,data=form).raise_for_status()
        row=self.pc.get('/api/journal').json()['items'][0]
        self.assertGreater(row['revision'],2)
        self.assertEqual(row['wins'],'私有正文')

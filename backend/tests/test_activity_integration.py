"""Synthetic message, meeting and reporting scenarios."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from backend import plugins
from backend.api import minutes
from backend.persistence.core_store import CoreStore
from backend.runtime_paths import account_scope
from backend.tests import test_mobile_workspace as fixture
from backend.todos import local_now


class ActivityTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown, self)
        with account_scope(self.account):
            data = {}
            for pid in ('minutes','inbox','weekly'):
                root = plugins.package_root(pid)
                root.mkdir(parents=True, exist_ok=True)
                (root/'view.html').write_text('<section></section>')
                data[pid] = dict(sha256=plugins.CATALOG[pid]['sha256'],enabled=False)
            plugins.save(data)
        for pid in data:
            self.grant(pid)
        self.day = local_now().date()
        self.pc.post('/api/inbox/paste',json=dict(text='内部周会。决议：采用甲方案。行动项：小林负责提交文档。')).raise_for_status()
        self.row = self.pc.get('/api/inbox').json()['items'][0]
        self.path = '/api/minutes/from-inbox/'+self.row['id']
        self.meeting = dict(id=uuid4().hex,day=str(self.day),title='合成周会',summary='未公开摘要',
                            decisions='甲方案',actions=[dict(title='提交文档',owner='小林')])
        self.req = dict(confirmed=True,meeting=self.meeting,posted_at=self.row['posted_at'])

    def grant(self, pid, sources=(), agent=False):
        self.pc.put('/api/plugins/'+pid,json=dict(enabled=True,permissions=plugins.OFFICIAL[pid][2],
                    sources=list(sources),agent=agent)).raise_for_status()

    def transfer(self):
        self.grant('minutes',['inbox'])
        self.pc.post(self.path,json=self.req).raise_for_status()

    def test_user_grant_preview_and_concurrent_confirmation(self):
        self.assertEqual(self.pc.post(self.path,json=self.req).status_code,403)
        self.grant('minutes',['inbox'])
        self.assertEqual(self.pc.post(self.path,json={**self.req,'confirmed':False}).status_code,422)
        self.assertEqual(self.pc.post(self.path,json={**self.req,'posted_at':1}).status_code,409)
        self.assertEqual(self.pc.get('/api/inbox/overview').json(),dict(pending=1,today=1))
        with ThreadPoolExecutor(3) as pool:
            results=list(pool.map(lambda _:self.pc.post(self.path,json=self.req).status_code,range(3)))
        self.assertEqual(results,[200]*3)
        self.assertEqual(self.pc.get('/api/minutes').json()['total'],1)
        self.assertEqual(self.pc.get('/api/inbox/overview').json()['pending'],0)
        self.assertEqual(self.pc.get('/api/inbox?status=done').json()['items'][0]['action']['target'],self.meeting['id'])
        self.assertEqual(self.pc.post(self.path,json={**self.req,'meeting':{**self.meeting,'id':uuid4().hex}}).status_code,409)
        self.assertEqual(self.pc.get('/api/todos').json(),[])

    def test_failure_rolls_back_both_writes(self):
        self.grant('minutes',['inbox'])
        write = minutes._put
        def fail(store,book,row):
            if book=='inbox_actions':
                raise RuntimeError('receipt fault')
            write(store,book,row)
        with account_scope(self.account),patch.object(minutes,'_put',side_effect=fail):
            with self.assertRaises(RuntimeError):
                minutes.from_message(self.row['id'], minutes.FromMessage.model_validate(self.req))
            self.assertFalse(CoreStore().read(minutes.BOOK))
        self.assertEqual(self.pc.get('/api/inbox/overview').json()['pending'],1)

    def test_report_matches_approved_actions_and_aggregate_export(self):
        self.transfer()
        self.grant('weekly',['inbox','minutes'])
        url = '/api/minutes/'+self.meeting['id']
        req = dict(revision=1,selected=[0],confirmed=True)
        self.pc.post(url+'/todos',json=req).raise_for_status()
        self.assertEqual(self.pc.post(url+'/todos',json=req).status_code,409)
        self.assertEqual(self.pc.get('/api/minutes/overview').json(),dict(active=1,unassigned=0,pending=1))
        self.assertEqual(self.pc.get('/api/minutes?follow=pending').json()['total'],1)
        tasks=self.pc.get('/api/todos').json()
        self.assertEqual(len(tasks),1)
        self.pc.post('/api/todos/'+tasks[0]['id']+'/complete').raise_for_status()
        self.assertEqual(self.pc.get('/api/minutes/overview').json()['pending'],0)
        self.assertEqual(self.pc.get('/api/minutes?follow=pending').json()['total'],0)
        self.pc.post(url+'/archive',json=dict(archived=True,revision=2)).raise_for_status()
        self.assertTrue(self.pc.get('/api/minutes?identity='+self.meeting['id']).json()['items'][0]['archived'])
        result=self.pc.get('/api/weekly?window=rolling').json()
        self.assertEqual(result['current']['inbox'],dict(processed=1,received=1))
        self.assertEqual(result['current']['minutes'],dict(count=1,linked=1,actions=1,completed=1))
        self.assertEqual(result['previous']['minutes']['count'],0)
        for pid in ('inbox','minutes'):
            for period, count in [('current',1),('previous',0)]:
                params={k:result[period][k] for k in ('start','end')}
                if pid=='inbox':
                    params['status']='all'
                self.assertEqual(self.pc.get('/api/'+pid,params=params).json()['total'],count)
        export=self.pc.get('/api/weekly/export.md?window=rolling&day='+str(self.day))
        self.assertIn('1 / 1 / 1',export.text)
        for private in ['未公开摘要','周会','甲方案','小林','提交文档',self.meeting['id']]:
            self.assertNotIn(private,export.text+str(result))

    def test_revoke_and_agent_scopes(self):
        self.transfer()
        self.assertNotIn('minutes',self.pc.get('/api/weekly').json()['current'])
        self.grant('weekly',['minutes','inbox'],agent=True)
        with account_scope(self.account):
            from backend.api.weekly import aggregate
            self.assertNotIn('minutes',aggregate(self.day,self.day,[],True)['current'])
        self.pc.put('/api/plugins/inbox',json=dict(enabled=False)).raise_for_status()
        self.assertEqual(self.pc.get('/api/inbox/overview').status_code,403)
        self.grant('inbox')
        self.assertEqual(self.pc.post(self.path,json=self.req).status_code,403)
        self.assertNotIn('inbox',self.pc.get('/api/weekly').json()['current'])
        self.assertNotIn('收到消息',self.pc.get('/api/weekly/export.md?day='+str(self.day)).text)
        self.pc.post('/api/auth/register',json=dict(username='NewSynthetic',password='synthetic-pass')).raise_for_status()
        self.assertEqual(self.pc.get('/api/minutes/overview').status_code,403)
        self.assertEqual(self.pc.get('/api/weekly').status_code,403)

    def test_calendar_and_rolling_boundaries(self):
        monday=self.day-timedelta(days=self.day.weekday())
        with patch('backend.api.weekly.local_now',return_value=local_now()-timedelta(days=self.day.weekday())):
            self.assertEqual(len(self.pc.get('/api/weekly').json()['current']['days']),1)
            rolling=self.pc.get('/api/weekly?window=rolling').json()
            self.assertEqual(rolling['current']['end'],str(monday))
            self.assertEqual(len(rolling['current']['days']),7)
            self.assertEqual(rolling['previous']['end'],str(monday-timedelta(days=7)))
            for query in ['window=invalid','window=rolling&day='+str(monday+timedelta(days=1))]:
                self.assertEqual(self.pc.get('/api/weekly?'+query).status_code,422)

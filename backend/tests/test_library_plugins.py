"""Isolated accounts, attachments and card schedules. No live model or personal data."""
import asyncio
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

from backend import plugins
from backend.runtime_paths import account_scope
from backend.tests import test_mobile_workspace as fixture
from backend.todos import LOCAL_TZ


class LibraryPlugins(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown, self)
        self.install(self.account)

    def install(self,account):
        with account_scope(account):
            states = {}
            for pid in ('filedesk','reviewcards','organizer'):
                root = plugins.package_root(pid)
                root.mkdir(parents=True,exist_ok=True)
                (root/'view.html').write_text('<section></section>',encoding='utf-8')
                states[pid] = dict(enabled=False,sha256=plugins.CATALOG[pid]['sha256'])
            plugins.save(states)
        for pid in states:
            self.enable(pid)

    def enable(self,pid,agent=False):
        self.pc.put('/api/plugins/'+pid,json=dict(enabled=True,permissions=plugins.OFFICIAL[pid][2],agent=agent)).raise_for_status()

    def upload(self,name,body):
        response = self.pc.post('/api/attachments/upload',files={'file':(name,body.encode(),'text/plain')})
        response.raise_for_status()
        return response.json()

    def memory(self,title,text):
        response = self.pc.post('/api/memory/entry',json=dict(title=title,text=text))
        response.raise_for_status()
        return response.json()

    def card(self):
        response = self.pc.post('/api/reviewcards',json=dict(question='合成问题',answer='合成答案'))
        response.raise_for_status()
        return response.json()

    def test_filename_vs_content_and_search(self):
        first = self.upload('资料.txt','合成实验报告 数据分析')
        self.upload('资料.txt','没有相同内容')
        self.upload('第二份.txt','合成实验报告 数据分析')
        totals = self.pc.get('/api/filedesk').json()['totals']
        self.assertEqual((totals['all'],totals['duplicates'],totals['groups'],totals['names']),(3,2,1,2))
        same = self.pc.get('/api/filedesk?group=duplicates').json()['items']
        self.assertEqual({f['filename'] for f in same},{'资料.txt','第二份.txt'})
        self.assertEqual(len({f['sha256'] for f in same}),1)
        rows = self.pc.get('/api/filedesk',params={'q':'合成 数据分析'}).json()
        self.assertEqual(rows['total'],2)
        self.assertEqual(self.pc.get(rows['items'][0]['download']).content,'合成实验报告 数据分析'.encode())
        path = '/api/filedesk/'+first['resource_id']+'/check'
        self.assertEqual(self.pc.post(path,json={'version':42}).status_code,409)
        self.pc.post(path,json={'version':first['version']}).raise_for_status()
        self.pc.post('/api/filedesk/refresh',json={}).raise_for_status()
        self.assertEqual(self.pc.get('/api/filedesk').json()['total'],3)

    def test_renaming_preserves_alias_and_bytes(self):
        original = self.upload('文档1.txt','合成正文')
        row = self.pc.get('/api/filedesk?group=rename').json()['items'][0]
        path = '/api/file-resources/'+original['resource_id']+'/rename'
        data = dict(version=row['version'],confirmed=True,filename='课程资料.pdf')
        self.assertEqual(self.pc.post(path,json=data).status_code,409)
        self.pc.post(path,json=dict(data,filename='课程资料.txt')).raise_for_status()
        self.assertEqual(self.pc.get(row['download']).status_code,409)
        new = self.pc.get('/api/filedesk',params={'q':'文档1'}).json()['items'][0]
        self.assertEqual(new['filename'],'课程资料.txt')
        self.assertEqual(self.pc.get(new['download']).content,'合成正文'.encode())

    def test_review_spacing_and_conflict(self):
        now = datetime(2026,12,31,23,55,tzinfo=LOCAL_TZ)
        with patch('backend.api.reviewcards.local_now',return_value=now) as clock:
            row = self.card()
            path = '/api/reviewcards/'+row['id']+'/grade'
            req = dict(revision=1,rating='again')
            result = self.pc.post(path,json=req).json()
            self.assertEqual(result['due']-row['due'],600000)
            self.assertEqual(self.pc.post(path,json=req).status_code,409)
            self.assertEqual(self.pc.post(path,json=dict(req,revision=2)).status_code,409)
            self.assertEqual(self.pc.get('/api/reviewcards').json()['totals']['studied'],1)
            clock.return_value = now + timedelta(minutes=10)
            self.assertEqual(self.pc.get('/api/reviewcards').json()['totals']['studied'],0)
            next_card = self.pc.post(path,json=dict(revision=2,rating='easy')).json()
            self.assertEqual(next_card['due']-result['due'],3*86400000)
            self.assertEqual(self.pc.get('/api/reviewcards').json()['total'],0)

    def test_card_edit_and_restore_conflict(self):
        row = self.card()
        path = '/api/reviewcards/'+row['id']
        self.pc.put(path,json=dict(question='新问题',answer='新答案',revision=1)).raise_for_status()
        self.pc.post(path+'/archive',json=dict(revision=2,archived=True)).raise_for_status()
        self.pc.post('/api/reviewcards',json=dict(question='新问题',answer='另一份答案')).raise_for_status()
        self.assertEqual(self.pc.post(path+'/archive',json=dict(revision=3,archived=False)).status_code,409)
        self.assertEqual(self.pc.get('/api/reviewcards?mode=archived').json()['total'],1)

    def test_no_auto_classification_and_atomic_undo(self):
        self.memory('合成项目报告','项目开发完成')
        self.memory('合成工作经历','实习经历')
        self.memory('两条线索','工作经历 项目经历')
        data = self.pc.get('/api/organizer').json()
        self.assertEqual(data['totals'],dict(pending=3,suggested=2,manual=1))
        self.assertEqual(self.pc.get('/api/organizer?category=project').json()['total'],1)
        items = [dict(id=r['id'],fingerprint=r['fingerprint']) for r in data['items']]
        payload = dict(items=items,category='project',confirmed=True)
        self.assertEqual(self.pc.post('/api/organizer/apply',json=dict(payload,confirmed=False)).status_code,422)
        saved = self.pc.post('/api/organizer/apply',json=payload)
        saved.raise_for_status()
        self.assertEqual(self.pc.get('/api/organizer').json()['total'],0)
        self.assertEqual(self.pc.post('/api/organizer/apply',json=payload).status_code,409)
        self.pc.post('/api/organizer/undo',json=dict(payload,items=saved.json()['items'])).raise_for_status()
        self.assertEqual(self.pc.get('/api/organizer').json()['total'],3)

    def test_stale_batch_changes_nothing(self):
        row = self.memory('合成反馈','项目经历')
        self.memory('项目验收','合成验收')
        items = [dict(id=r['id'],fingerprint=r['fingerprint']) for r in self.pc.get('/api/organizer').json()['items']]
        self.pc.put('/api/memory/entry/'+row['id'],json={'title':'标题已经改变'}).raise_for_status()
        response = self.pc.post('/api/organizer/apply',json=dict(items=items,category='project',confirmed=True))
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.pc.get('/api/organizer').json()['total'],2)

    def test_private_counts_and_other_account(self):
        from backend.conversation_agent import TOOLS
        self.card()
        self.memory('合成资料','合成答案')
        self.upload('合成资料.txt','合成文件')
        self.assertEqual(len(self.pc.get('/api/reviewcards/sources').json()['items']),1)
        names = ['filedesk_counts','organizer_counts','review_progress']
        self.assertTrue(set(names).isdisjoint(self.pc.get('/api/conversation-agent/capabilities').json()['tools']))
        for pid in ('filedesk','organizer','reviewcards'):
            self.enable(pid,agent=True)
        with account_scope(self.account):
            for name in names:
                output = asyncio.run(TOOLS.dispatch({'id':'synthetic','input':{}},name,{}))
                self.assertNotIn('合成',str(output))
        link = self.pc.get('/api/filedesk').json()['items'][0]['download']
        user = self.pc.post('/api/auth/register',json=dict(username='OtherLibrary',password='test-other-user')).json()
        self.assertEqual(self.pc.get('/api/reviewcards').status_code,403)
        self.install(user['account']['id'])
        for pid in ('filedesk','organizer','reviewcards'):
            self.assertEqual(self.pc.get('/api/'+pid).json()['total'],0)
        self.assertEqual(self.pc.get(link).status_code,404)

    def test_backup(self):
        self.card()
        data = dict(categories=['reviewcards'],password='private-test-pass')
        self.assertEqual(self.pc.post('/api/backup/export',json=dict(data,archive_format='compatible')).status_code,400)
        result = self.pc.post('/api/backup/export',json=data)
        result.raise_for_status()
        self.assertNotIn('合成答案'.encode(),result.content)
        files = {'file':('export.zip',result.content)}
        form = dict(password=data['password'],categories='["reviewcards"]',mode='replace')
        self.pc.post('/api/backup/import',files=files,data=form).raise_for_status()
        restored = self.pc.get('/api/reviewcards').json()['items'][0]
        self.assertGreater(restored['revision'],1)
        self.assertEqual(restored['answer'],'合成答案')

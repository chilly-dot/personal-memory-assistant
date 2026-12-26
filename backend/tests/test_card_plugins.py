"""Synthetic profiles only. No remote websites or models."""
import asyncio
import json
import unittest
from datetime import timedelta
from uuid import uuid4

from backend import plugins
from backend.plugin_cards import CARD_PLUGINS
from backend.runtime_paths import account_scope
from backend.tests import test_mobile_workspace as fixture
from backend.todos import local_now


class CardTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown,self)
        self.install(self.account)

    def install(self,account):
        with account_scope(account):
            states = {}
            for pid in CARD_PLUGINS:
                root = plugins.package_root(pid)
                root.mkdir(parents=True,exist_ok=True)
                (root/'view.html').write_text('<section></section>',encoding='utf-8')
                states[pid] = dict(enabled=False,sha256=plugins.CATALOG[pid]['sha256'])
            plugins.save(states)
        for pid in CARD_PLUGINS:
            self.enable(pid)

    def enable(self,pid,agent=False):
        self.pc.put('/api/plugins/'+pid,json=dict(enabled=True,permissions=plugins.OFFICIAL[pid][2],
                    agent=agent,sources=[])).raise_for_status()

    def data(self,pid,**kw):
        extra = dict(quicknotes={'pinned':False},readinglist={'url':'https://example.org','progress':35},
                     decisions=dict(review=str(local_now().date()),outcome='',alternatives='B'))
        return {**dict(id=uuid4().hex,revision=0,title='合成标题',text='合成笔记',tags=['项目']),
                **extra[pid],**kw}

    def create(self,pid,**kw):
        row=self.data(pid,**kw)
        result=self.pc.post('/api/'+pid,json=row)
        result.raise_for_status()
        return row

    def test_notes_search_pin_and_pages(self):
        for i in range(21):
            self.create('quicknotes',title=str(i))
        self.create('quicknotes',title='',pinned=True,text='MyIdea 100%')
        result=self.pc.get('/api/quicknotes?q=项目').json()
        self.assertEqual((len(result['items']),result['total']),(20,22))
        self.assertTrue(result['items'][0]['pinned'])
        self.assertEqual(len(self.pc.get('/api/quicknotes?offset=20').json()['items']),2)
        for term in ['myidea','%']:
            self.assertEqual(self.pc.get('/api/quicknotes',params={'q':term}).json()['total'],1)
        self.assertEqual(self.pc.get('/api/quicknotes?q=revision').json()['total'],0)
        for patch in [dict(text=' '),dict(tags=['a']*9),dict(updated='bad')]:
            self.assertEqual(self.pc.post('/api/quicknotes',json=self.data('quicknotes',**patch)).status_code,422)

    def test_link_validation_duplicates_and_progress(self):
        path='/api/readinglist'
        for url in ('file:///tmp/file','https://a:b@example.org','javascript:alert(1)','https://','https://x:a'):
            self.assertEqual(self.pc.post(path,json=self.data('readinglist',url=url)).status_code,422)
        row=self.create('readinglist')
        self.assertEqual(self.pc.post(path,json=self.data('readinglist',url='https://EXAMPLE.ORG/')).status_code,409)
        self.assertEqual(self.pc.post(path,json=dict(row,progress=101,revision=1)).status_code,422)
        self.pc.post(path,json=dict(row,revision=1,progress=100)).raise_for_status()
        self.assertEqual(self.pc.get(path+'?bucket=done').json()['total'],1)

    def test_reviews(self):
        path='/api/decisions'
        later=str(local_now().date()+timedelta(days=1))
        row=self.create('decisions')
        self.create('decisions',review=later)
        self.assertEqual(self.pc.get(path).json()['items'][0]['id'],row['id'])
        self.assertEqual(self.pc.get(path+'?bucket=due').json()['total'],1)
        self.pc.post(path,json=dict(row,revision=1,outcome='符合预期')).raise_for_status()
        self.assertEqual(self.pc.get(path+'?bucket=reviewed&q=预期').json()['total'],1)
        self.assertEqual(self.pc.post(path,json=self.data('decisions',review='2026-02-30')).status_code,422)

    def test_stale_revision_archive_restore_delete(self):
        for pid in CARD_PLUGINS:
            row=self.create(pid)
            path='/api/'+pid
            resource=path+'/'+row['id']+'/'
            self.assertEqual(self.pc.post(path,json=row).status_code,409)
            self.assertEqual(self.pc.post(resource+'delete',json={'revision':1}).status_code,409)
            self.pc.post(resource+'archive',json={'revision':1}).raise_for_status()
            self.assertEqual(self.pc.post(path,json=dict(row,revision=1)).status_code,409)
            self.assertEqual(self.pc.get(path).json()['total'],0)
            self.pc.post(resource+'restore',json={'revision':2}).raise_for_status()
            self.pc.post(resource+'archive',json={'revision':3}).raise_for_status()
            self.pc.post(resource+'delete',json={'revision':4}).raise_for_status()
            self.assertEqual(self.pc.get(path+'?bucket=archived').json()['total'],0)

    def test_isolation_and_summary_permissions(self):
        from backend.conversation_agent import TOOLS
        tools=lambda:self.pc.get('/api/conversation-agent/capabilities').json()['tools']
        initial=tools()
        for pid in CARD_PLUGINS:
            self.create(pid)
            self.assertNotIn(pid+'_counts',initial)
            self.enable(pid,True)
        allowed=tools()
        for pid in CARD_PLUGINS:
            name=pid+'_counts'
            self.assertIn(name,allowed)
            with account_scope(self.account):
                result=asyncio.run(TOOLS.dispatch({'id':'test','input':{}},name,{}))
                self.assertIn('active',str(result))
                self.assertNotIn('合成',str(result))
                self.assertNotIn('example.org',str(result))
        other=self.pc.post('/api/auth/register',json=dict(username='OtherCards',password='other-test-user')).json()
        for pid in CARD_PLUGINS:
            self.assertNotEqual(self.pc.get('/api/'+pid).status_code,200)
        self.install(other['account']['id'])
        for pid in CARD_PLUGINS:
            self.assertEqual(self.pc.get('/api/'+pid).json()['total'],0)

    def test_backup(self):
        for pid in CARD_PLUGINS:
            self.create(pid)
        form=dict(categories=list(CARD_PLUGINS),password='qa-only-backup-pass')
        self.assertEqual(self.pc.post('/api/backup/export',json=dict(form,archive_format='compatible')).status_code,400)
        backup=self.pc.post('/api/backup/export',json=form)
        backup.raise_for_status()
        self.assertNotIn('合成笔记'.encode(),backup.content)
        for pid in CARD_PLUGINS:
            row=self.pc.get('/api/'+pid).json()['items'][0]
            self.pc.post('/api/'+pid+'/'+row['id']+'/archive',json={'revision':1}).raise_for_status()
        self.pc.post('/api/backup/import',files={'file':('cards.zip',backup.content)},
                     data=dict(password=form['password'],categories=json.dumps(form['categories']),mode='replace')).raise_for_status()
        for pid in CARD_PLUGINS:
            restored=self.pc.get('/api/'+pid).json()['items'][0]
            self.assertEqual(restored['text'],'合成笔记')
            self.assertGreater(restored['revision'],2)

    def test_merge_duplicate_link_preserves_both_notes(self):
        pid = 'readinglist'
        first=self.create(pid,text='原笔记')
        form=dict(categories=[pid],password='qa-only-merge-pass')
        backup=self.pc.post('/api/backup/export',json=form)
        backup.raise_for_status()
        path='/api/readinglist/'+first['id']
        self.pc.post(path+'/archive',json={'revision':1}).raise_for_status()
        self.pc.post(path+'/delete',json={'revision':2}).raise_for_status()
        self.create(pid,text='本机笔记')
        self.pc.post('/api/backup/import',files={'file':('cards.zip',backup.content)},
                     data=dict(password=form['password'],categories=json.dumps([pid]),mode='merge')).raise_for_status()
        self.assertEqual(self.pc.get('/api/readinglist').json()['total'],1)
        self.assertEqual(self.pc.get('/api/readinglist').json()['items'][0]['text'],'本机笔记')
        self.assertEqual(self.pc.get('/api/readinglist?bucket=archived').json()['items'][0]['text'],'原笔记')
        other=self.pc.post('/api/auth/register',json=dict(username='MergeCards',password='other-test-user')).json()
        self.install(other['account']['id'])
        blocked=self.pc.post('/api/backup/import',files={'file':('cards.zip',backup.content)},
                             data=dict(password=form['password'],categories=json.dumps([pid]),mode='merge'))
        self.assertEqual(blocked.status_code,403)
        self.assertEqual(self.pc.get('/api/readinglist').json()['total'],0)

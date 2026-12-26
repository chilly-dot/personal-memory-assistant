"""Synthetic mobile sync and two opt-in official plugins. No external calls."""
from uuid import uuid4
import unittest
import time
from unittest.mock import patch

from backend import plugins
from backend.tests import test_mobile_workspace as fixture


class FirstRound(unittest.TestCase):
    op=fixture.WorkspaceTests.op
    push=fixture.WorkspaceTests.push

    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown,self)
        # Only substitute the package directory. Use actual profile grants and checks.
        self.enterContext(patch.object(plugins,'package_root',lambda pid:plugins.BASE/'extensions'/pid))
        from backend.runtime_paths import account_scope
        with account_scope(self.account):
            plugins.save({pid:{'enabled':False,'sha256':plugins.CATALOG[pid]['sha256']}
                          for pid in ('inbox','ledger','diet')})
        self.enable('inbox')
        self.enable('ledger')

    def enable(self,pid,share=False,agent=False):
        res=self.pc.put('/api/plugins/'+pid,json=dict(enabled=True,permissions=plugins.OFFICIAL[pid][2],
                                                    agent=agent,share=share))
        self.assertEqual(res.status_code,200,res.text)

    def paste(self,text):
        result=self.pc.post('/api/inbox/paste',json={'text':text})
        self.assertEqual(result.status_code,200,result.text)
        return result.json()['id']

    def notification(self,text,package='edu.test'):
        return self.op('notification',values=dict(text=text,title='通知',package=package,
                       source_key=uuid4().hex,posted_at=int(time.time()*1000)))

    def test_change_idempotent_and_revision_guard(self):
        identity=self.paste('请于明天下午5点前提交开题报告')
        self.assertEqual(identity,self.paste('请于明天下午5点前提交开题报告'))
        hint=self.pc.get('/api/inbox').json()['items'][0]['hint']
        self.assertEqual(hint['title'],'提交开题报告')
        self.assertTrue(hint['due'].endswith('T17:00'))
        path='/api/inbox/decide/'+identity
        decision=dict(action='todo',title=hint['title'],due=hint['due'])
        self.pc.post(path,json=decision).raise_for_status()
        self.assertTrue(self.pc.post(path,json=decision).json()['duplicate'])
        change=self.paste('开题报告提交时间延长至后天下午6点')
        item=self.pc.get('/api/inbox').json()['items'][0]
        self.assertEqual(len(item['matches']),1)
        match=item['matches'][0]
        path='/api/inbox/decide/'+change
        update=dict(action='update',due=item['hint']['due'],target=match['id'],revision=match['revision'])
        self.assertEqual(self.pc.post(path,json=dict(update,revision=97)).status_code,409)
        self.pc.post(path,json=update).raise_for_status()
        todos=self.pc.get('/api/todos').json()
        self.assertEqual(len(todos),1)
        self.assertEqual(todos[0]['due_at'],update['due'])

    def test_native_rule_and_sensitive_text(self):
        first=self.notification('报名说明')
        self.push(first).raise_for_status()
        self.assertEqual(self.pc.get('/api/todos').json(),[])
        self.pc.put('/api/inbox/rule',json=dict(source_id='n-'+first['item_id'],keyword='提交')).raise_for_status()
        time.sleep(.01)
        for text in ('验证码 1234 明天10:00提交作业','明天提交作业','取消明天10:00提交作业',
                     '明天10:00提交材料，后天12:00提交资料'):
            self.push(self.notification(text)).raise_for_status()
        self.push(self.notification('明天10:00提交简历','other.app')).raise_for_status()
        self.assertNotIn('1234',str([r['text'] for r in self.pc.get('/api/inbox').json()['items']]))
        self.assertEqual(self.pc.get('/api/todos').json(),[])
        op=self.notification('请在明天10:00前提交实验报告')
        self.push(op).raise_for_status()
        self.push(op).raise_for_status()
        self.assertEqual(len(self.pc.get('/api/todos').json()),1)
        self.pc.put('/api/plugins/inbox',json=dict(enabled=False)).raise_for_status()
        self.push(self.notification('明天12:00提交立项申请')).raise_for_status()
        self.enable('inbox')
        self.assertIsNone(self.pc.get('/api/inbox').json()['rule'])
        self.assertEqual(len(self.pc.get('/api/todos').json()),1)

    def test_separate_permissions_and_confirmed_totals(self):
        i=self.paste('米村拌饭支付26.10元')
        url='/api/inbox/decide/'+i
        req=dict(action='bill',title='米村拌饭',amount='26.10',category='餐饮')
        self.assertEqual(self.pc.post(url,json=req).status_code,403)
        self.enable('inbox',share=True)
        self.pc.post(url,json=req).raise_for_status()
        self.pc.post(url,json=req).raise_for_status()
        result=self.pc.get('/api/ledger').json()
        self.assertEqual(result['totals'],dict(expense=0,income=0,drafts=1))
        row=result['entries'][0]
        path='/api/ledger/entries/'+row['id']
        edit={k:row[k] for k in ('day','amount','kind','category','merchant','note','revision')}
        self.pc.put(path,json=edit).raise_for_status()
        self.assertEqual(self.pc.put(path,json=edit).status_code,409)
        self.assertEqual(self.pc.get('/api/ledger').json()['totals']['expense'],2610)
        meal='/api/ledger/meal/'+row['id']
        body=dict(name='照烧鸡腿饭',meal='lunch',revision=2)
        self.assertEqual(self.pc.post(meal,json=body).status_code,403)
        self.enable('diet')
        self.enable('ledger',share=True)
        draft=self.pc.post(meal,json=body)
        self.assertEqual(draft.status_code,200,draft.text)
        self.assertEqual(self.pc.post(meal,json=body).json(),draft.json())
        self.pc.put('/api/plugins/ledger',json=dict(enabled=False)).raise_for_status()
        self.assertEqual(self.pc.get('/api/ledger').status_code,403)
        self.enable('ledger')
        self.assertFalse(self.pc.get('/api/inbox').json()['linked'])
        self.assertEqual(self.pc.get('/api/ledger').json()['totals']['expense'],2610)
        self.pc.post('/api/auth/register',json={'username':'otherledger','password':'synthetic-password'}).raise_for_status()
        self.assertEqual(self.pc.get('/api/ledger').status_code,403)

    def test_import_cents_undo_and_csv_safety(self):
        raw='日期,收支,商户,金额\n2026-12-01,支出,=SUM(1),0.10\n2026-12-02,支出,测试,0.20\n2026-12-03,支出,失败,1.235\n'
        result=self.pc.post('/api/ledger/preview',files={'file':('a.csv',raw.encode())}).json()
        self.assertEqual(result['skipped'],1)
        for n in (2,0):
            self.assertEqual(self.pc.post('/api/ledger/import',json={'items':result['items']}).json()['created'],n)
        path='/api/ledger?month=2026-12'
        for row in self.pc.get(path).json()['entries']:
            url='/api/ledger/entries/'+row['id']
            self.pc.put(url,json={k:row[k] for k in ('day','merchant','amount','revision')}).raise_for_status()
        result=self.pc.get(path).json()
        self.assertEqual(result['totals']['expense'],30)
        self.assertEqual(len(result['trend']),6)
        self.assertEqual(result['trend']['2026-12'],30)
        self.assertEqual(self.pc.get('/api/ledger?month=2027-01').json()['trend']['2026-12'],30)
        self.assertIn("'=SUM",self.pc.get('/api/ledger/export.csv?month=2026-12').text)
        self.pc.post(url+'/delete',json={'revision':2}).raise_for_status()
        self.assertEqual(self.pc.get(path).json()['totals']['expense'],20)
        self.pc.post(url+'/undo',json={'revision':3}).raise_for_status()
        self.assertEqual(self.pc.get(path).json()['totals']['expense'],30)
        budget=dict(month='2026-12',amount='0.20',revision=0)
        self.pc.put('/api/ledger/budget',json=budget).raise_for_status()
        self.assertEqual(self.pc.put('/api/ledger/budget',json=budget).status_code,409)

    def test_encrypted_backup_and_restore(self):
        self.paste('今日笔记')
        self.pc.post('/api/ledger/entries',json=dict(day='2026-12-01',amount='26.10',merchant='合成店铺',token=uuid4().hex)).raise_for_status()
        selection=dict(categories=['ledger','inbox'],password='synthetic-backup')
        self.assertEqual(self.pc.post('/api/backup/export',json=dict(selection,archive_format='compatible')).status_code,400)
        result=self.pc.post('/api/backup/export',json=selection)
        result.raise_for_status()
        self.assertNotIn('合成店铺'.encode(),result.content)
        files={'file':('test.zip',result.content)}
        data=dict(password=selection['password'],categories='["inbox","ledger"]',mode='replace')
        preview=self.pc.post('/api/backup/preview',files=files,data=data)
        self.assertEqual(preview.status_code,200,preview.text)
        self.assertEqual({row['key'] for row in preview.json()['categories']},{'ledger','inbox'})
        self.paste('临时消息')
        restored=self.pc.post('/api/backup/import',files=files,data=data)
        self.assertEqual(restored.status_code,200,restored.text)
        self.assertEqual(self.pc.get('/api/inbox').json()['pending'],1)
        self.assertEqual(self.pc.get('/api/ledger?month=2026-12').json()['totals']['expense'],2610)

    def test_chat_can_only_draft_and_only_summary_reaches_model(self):
        import asyncio
        from backend.runtime_paths import account_scope
        from backend.conversation_agent import TOOLS
        self.enable('ledger',agent=True)
        data=dict(day='2026-12-01',amount='5.50',merchant='模拟收据')
        with account_scope(self.account):
            task={'id':uuid4().hex,'input':{}}
            draft=asyncio.run(TOOLS.dispatch(task,'draft_ledger_entry',data))
            self.assertEqual(draft['status'],'draft')
            result=asyncio.run(TOOLS.dispatch(task,'ledger_summary',{'month':'2026-12'}))
            self.assertEqual(result['totals']['drafts'],1)
            self.assertEqual(result['totals']['expense'],0)
            self.assertNotIn('模拟收据',str(result))
            self.assertNotIn('entries',result)

    def test_tools_are_opt_in(self):
        def names():
            return self.pc.get('/api/conversation-agent/capabilities').json()['tools']
        self.assertNotIn('inbox_count',names())
        self.enable('ledger',agent=True)
        self.enable('inbox',agent=True)
        self.assertTrue({'inbox_count','draft_ledger_entry','ledger_summary'}<=set(names()))
        self.enable('ledger')
        self.assertNotIn('ledger_summary',names())

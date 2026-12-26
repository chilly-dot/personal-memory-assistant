"""Calendar actions with isolated account storage and no live model calls."""
import asyncio
import unittest
from datetime import date,timedelta
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from backend import chat_history_actions as history
from backend.tests import test_chat_corrections as base
from backend.tests.test_chat_records import chat,request,post,diet,ledger


def payment(day,merchant='米村拌饭',meal='lunch',price='26',separate=False):
    data=ledger.Entry(day=day,amount=price,merchant=merchant,category='餐饮')
    return ledger.insert(chat.CoreStore(),data,uuid4().hex,'手动',False,slot=meal,separate=separate)


def legacy_pair(day):
    a=payment(day,'食堂','breakfast','8')
    b=payment(day,'食堂','breakfast','8',True)
    b['confirmed_separate']=False
    ledger._put(chat.CoreStore(),ledger.BOOK,b)
    return a,b


DELETE='把今天重复记录的那笔早餐支出删掉'
CONFIRM='确认删除重复支出'


class History(unittest.TestCase):
    enable=base.Corrections.enable
    summary=base.Corrections.summary

    def setUp(self):
        base.Corrections.setUp(self)
        self.yesterday=str(chat.local_now().date()-timedelta(days=1))

    def test_calendar(self):
        today=date(2026,1,1)
        for token,expected in [('上周五','2025-12-26'),('本周一','2025-12-29'),('前天','2025-12-30'),
                               ('12月31号','2025-12-31'),('2024/2/29','2024-02-29'),('2025年1月1日','2025-01-01')]:
            self.assertEqual(str(history.calendar_day(token,today)),expected)
        with self.assertRaises(ValueError):history.calendar_day('2025-02-29',today)

    def test_merchants_cross_chat_and_undo(self):
        old=payment(self.yesterday)
        other=payment(self.yesterday,'食堂')
        today=payment(self.day)
        task=request('昨天中午米村拌饭那笔钱改成28元')
        result=post(task)
        self.assertTrue(result['undoable'],result)
        self.assertEqual(result['ledger']['id'],old['id'])
        self.assertEqual(ledger.find(chat.CoreStore(),old['id'])['amount'],'28.00')
        for row in (other,today):self.assertEqual(ledger.find(chat.CoreStore(),row['id']),row)
        chat.undo(task['id'])
        self.assertEqual(ledger.find(chat.CoreStore(),old['id'])['amount'],'26.00')

    def test_cross_chat_joint(self):
        first=request('昨天中午吃米村拌饭花了26元，吃了一份香辣鱿鱼330大卡，还有600g米饭')
        original=post(first)
        t=request('昨天午餐更正为880大卡，实付28元')
        changed=post(t)
        self.assertTrue(changed['undoable'],changed)
        self.assertEqual(changed['ledger']['id'],original['ledger']['id'])
        self.assertEqual(diet.diet_store.summary(self.yesterday)['totals']['kcal'],880)
        chat.undo(t['id'])
        self.assertEqual(diet.diet_store.summary(self.yesterday)['totals']['kcal'],1026)
        chat.undo(first['id'])
        self.assertEqual(diet.diet_store.summary(self.yesterday)['entries'],[])
        self.assertEqual(ledger.find(chat.CoreStore(),original['ledger']['id'])['status'],'deleted')

    def test_unlinked_pair(self):
        post(request('昨天午餐吃了一碗米饭'))
        bill=payment(self.yesterday)
        result=post(request('昨天午餐更正为400大卡，实付28元'))
        self.assertFalse(result['undoable'])
        self.assertEqual(ledger.find(chat.CoreStore(),bill['id']),bill)
        self.assertEqual(diet.diet_store.summary(self.yesterday)['totals']['kcal'],174)

    def test_supplement(self):
        day=str(history.calendar_day('上周五',chat.local_now().date()))
        action=request('上周五晚餐少记了一份鸡胸肉')
        saved=post(action)
        self.assertTrue(saved['undoable'],saved)
        self.assertIn(day,str(saved['lines']))
        self.assertFalse(post(request('上周五晚餐补记一份鸡胸肉'))['undoable'])
        self.assertEqual(diet.diet_store.summary(day)['meals']['dinner']['kcal'],247.5)
        self.assertEqual(len(self.summary()['entries']),0)
        chat.undo(action['id'])
        self.assertEqual(len(diet.diet_store.summary(day)['entries']),0)

    def test_duplicate_and_restore(self):
        a,b=legacy_pair(self.day)
        task=request(DELETE)
        preview=post(task)
        self.assertIn('尚未删除',str(preview))
        self.assertEqual(ledger.find(chat.CoreStore(),b['id']),b)
        yes=request(CONFIRM,task)
        result=post(yes)
        self.assertTrue(result['undoable'],result)
        self.assertEqual(ledger.find(chat.CoreStore(),a['id']),a)
        self.assertEqual(ledger.find(chat.CoreStore(),b['id'])['status'],'deleted')
        self.assertFalse(post(request(CONFIRM,task))['undoable'])
        chat.undo(yes['id'])
        self.assertEqual(ledger.find(chat.CoreStore(),b['id'])['status'],'posted')
        self.assertFalse(post(request(CONFIRM,task))['undoable'])

    def test_no_implicit_delete(self):
        payment(self.day,'食堂','breakfast','8')
        payment(self.day,'食堂','breakfast','8',True)
        self.assertNotIn('duplicate_review',post(request(DELETE)))
        self.assertFalse(post(request(CONFIRM))['undoable'])
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],1600)

    def test_stale_and_expired(self):
        a,b=legacy_pair(self.day)
        p=request(DELETE)
        post(p)
        with patch.object(chat,'local_now',return_value=chat.local_now()+timedelta(minutes=11)):
            self.assertFalse(post(request(CONFIRM,p))['undoable'])
        ledger.change_status(a['id'],'delete',ledger.Revision(revision=1))
        self.assertFalse(post(request(CONFIRM,p))['undoable'])
        self.assertEqual(ledger.find(chat.CoreStore(),b['id']),b)

    def test_choose_and_recheck(self):
        a=payment(self.yesterday)
        b=payment(self.yesterday,'食堂')
        q=request('昨天午餐那笔钱改成28元')
        self.assertIn('请回复',str(post(q)))
        choice=post(request('第2条',q))
        self.assertEqual(choice['ledger']['id'],b['id'])
        self.assertEqual(ledger.find(chat.CoreStore(),a['id']),a)
        self.assertFalse(post(request('第2条',q))['undoable'])

    def test_report(self):
        self.assertIn('暂无',str(post(request('最近一周我的饮食有什么问题？'))))
        post(request('今天午餐吃了一碗米饭'))
        post(request('昨天晚餐吃了两个鸡蛋'))
        report=post(request('最近一周我的饮食有什么问题？'))
        self.assertFalse(report['undoable'])
        self.assertIn('2/7',str(report))
        self.assertIn('164.5',str(report))
        self.assertIn('5 天完全没有记录',str(report))

    def test_lookup_is_read_only(self):
        post(request('昨天午餐吃了一碗米饭'))
        row=payment(self.yesterday)
        payment(self.yesterday,'夜市','dinner','20')
        before=diet.diet_store.summary(self.yesterday)['entries']
        result=post(request('昨天中午我吃了什么，花了多少钱？'))
        self.assertFalse(result['undoable'])
        self.assertIn('米饭',str(result))
        self.assertIn('26.00 元',str(result))
        self.assertEqual(ledger.find(chat.CoreStore(),row['id']),row)
        self.assertEqual(diet.diet_store.summary(self.yesterday)['entries'],before)
        self.enable('ledger',agent=False)
        self.assertNotIn('26.00',str(post(request('昨天午饭花了多少钱？'))))
        self.assertIn('174 千卡',str(post(request('昨天午餐吃了什么？'))))

    def test_guards(self):
        payment(self.yesterday)
        for text in ('昨天午餐改为28元吗？','上周五晚餐不要补记一份鸡胸肉','上周五晚餐朋友漏记了一个鸡蛋',
                     '删除所有早餐支出','昨天午餐实付改成-10元','2025-02-29午餐改成28元','今天昨天午餐改为28元',
                     '如果昨天午餐改为25元','上周五晚餐补记鸡蛋花了8元','2099-01-01午餐补记一个鸡蛋'):
            self.assertFalse((post(request(text)) or {}).get('undoable'),text)
        self.enable('ledger',agent=False)
        self.assertFalse((post(request('昨天午餐改为28元')) or {}).get('undoable'))

    def test_endpoint(self):
        from backend import conversation_agent as agent,agent_store
        def launch(store,task):
            task.update(status='running',phase='planning')
            store.save(task)
        def send(text):
            path='/api/conversation-agent/tasks'
            with patch.object(agent,'launch',launch):
                response=self.pc.post(path,json={'text':text})
            self.assertEqual(response.status_code,202,response.text)
            key=response.json()['id']
            asyncio.run(agent.run_loop(agent_store.TaskStore(),key))
            path+='/'+key
            value=self.pc.get(path).json()
            self.assertEqual(value['status'],'completed',value.get('error'))
            return path,value
        legacy_pair(self.day)
        self.assertIn('尚未删除',send(DELETE)[1]['reply'])
        path,response=send(CONFIRM)
        self.assertTrue(response['chat_record']['duplicate_removed'])
        self.assertEqual(self.pc.post(path+'/undo-record').status_code,200)
        self.assertIn('饮食回顾',send('最近一周我的饮食有什么问题？')[1]['reply'])

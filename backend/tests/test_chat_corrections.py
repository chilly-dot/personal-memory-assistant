"""Conversation corrections run through the real diet and ledger stores."""
import unittest
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import timedelta
from unittest.mock import patch

from fastapi import HTTPException
from backend.tests import test_chat_records as base
from backend.tests.test_chat_records import chat,diet,ledger,request,post


MEAL='我今天晚上吃的食堂，一份南瓜，一份青菜，一份花菜，大概400大卡，花了8r'
FIX='刚才晚餐记错了，实际是350大卡，花了10块钱'


def follow(text,*tasks):
    return request(text)|{'recent_task_results':[dict(task_id=t['id']) for t in tasks]}


class Corrections(unittest.TestCase):
    enable=base.ChatRecords.enable
    summary=base.ChatRecords.summary

    def setUp(self):
        base.ChatRecords.setUp(self)
        self.enterContext(patch('backend.diet_ai.configured',return_value=False))
        self.enterContext(patch('backend.llm.client.llm_client.chat',side_effect=AssertionError('unexpected call')))

    def check(self,kcal,cents):
        self.assertEqual(self.summary()['totals']['kcal'],kcal)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],cents)

    def test_conversation_endpoint(self):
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
            task=self.pc.get(path).json()
            self.assertEqual(task['status'],'completed',task.get('error'))
            return path,task
        send(MEAL)
        path,task=send(FIX)
        self.assertIn('已更正',task['reply'])
        self.assertTrue(task['chat_record']['correction'])
        self.check(350,1000)
        self.assertEqual(self.pc.post(path+'/undo-record').status_code,200)
        self.check(400,800)

    def test_joint_retry_and_undo(self):
        first=request(MEAL)
        original=post(first)
        self.check(400,800)
        second=request(FIX,first)
        saved=post(second)
        self.assertTrue(saved['undoable'],saved)
        self.assertEqual(saved['ledger']['id'],original['ledger']['id'])
        self.assertIn('350',str(saved['lines']))
        self.assertIn('南瓜',self.summary()['entries'][0]['notes'])
        self.check(350,1000)
        self.assertEqual(saved['entries'],post(second)['entries'])
        self.assertFalse(post(follow(FIX,second,first))['undoable'])
        chat.undo(second['id'])
        self.check(400,800)
        self.assertTrue(chat.undo(second['id'])['undone'])
        chat.undo(first['id'])
        self.check(0,0)

    def test_multiple_turns_and_independent_fields(self):
        a=request(MEAL)
        post(a)
        b=request('把刚才的晚餐改成360大卡',a)
        self.assertTrue(post(b)['undoable'])
        self.check(360,800)
        c=follow('刚才那笔实付改为12.50元',b,a)
        self.assertTrue(post(c)['undoable'])
        self.check(360,1250)
        d=follow('晚餐更正为365千卡，实付9r',c,b,a)
        self.assertTrue(post(d)['undoable'])
        self.check(365,900)
        for t in (d,c,b):
            chat.undo(t['id'])
        self.check(400,800)

    def test_old_value_must_match(self):
        a=request(MEAL)
        post(a)
        for text in ('晚餐热量从450大卡改为350大卡，实付10元','刚才那顿饭从9元改为10元，热量改成350大卡',
                     '刚才晚餐从8元改为350大卡'):
            self.assertFalse(post(request(text,a))['undoable'])
            self.check(400,800)
        result=post(request('刚才那顿饭不是400大卡，是350大卡，支出从8元改为10元',a))
        self.assertTrue(result['undoable'],result)
        self.check(350,1000)

    def test_ask_for_slot_then_answer(self):
        first=request('早餐一个鸡蛋，午餐一碗米饭')
        post(first)
        second=request('刚才记错了，改成300大卡',first)
        answer=post(second)
        self.assertIn('请回复',str(answer))
        self.assertFalse(answer['undoable'])
        self.assertTrue(post(follow('午餐',second,first))['undoable'])
        self.assertEqual(self.summary()['meals']['lunch']['kcal'],300)
        self.assertEqual(self.summary()['meals']['breakfast']['kcal'],77.5)

    def test_supply_missing_values(self):
        first=request(MEAL)
        post(first)
        question=request('刚才晚餐记错了',first)
        self.assertIn('最终数值',str(post(question)))
        self.check(400,800)
        followup=post(request('350大卡，实付10元',question))
        self.assertTrue(followup['undoable'],followup)
        self.check(350,1000)

    def test_named_dish(self):
        a=request('早餐一个鸡蛋和一碗米饭')
        post(a)
        b=request('刚才的鸡蛋改成90大卡',a)
        result=post(b)
        self.assertTrue(result['undoable'],result)
        self.assertEqual(len(self.summary()['entries']),2)
        self.check(264,0)
        self.assertFalse(post(request('早餐的豆浆改成50大卡',b))['undoable'])
        self.check(264,0)

    def test_ambiguity_and_expiry(self):
        a=request('午餐吃了一个鸡蛋')
        b=request('晚餐吃了一碗米饭')
        post(a);post(b)
        q=follow('更正为230大卡',b,a)
        self.assertFalse(post(q)['undoable'])
        with patch.object(chat,'local_now',return_value=chat.local_now()+timedelta(minutes=11)):
            self.assertIn('过期',str(post(request('第2条',q))))
        self.assertTrue(post(request('第2条',q))['undoable'])
        self.assertEqual(self.summary()['meals']['lunch']['kcal'],230)

    def test_incomplete_stale_or_wrong_day(self):
        a=request(MEAL)
        old=post(a)
        for text in ('昨天晚餐改成100大卡','刚才午餐改为100大卡','刚才晚餐记错了',
                     '刚才的晚餐改为350大卡，实付0元','晚餐改为350大卡或380大卡',
                     '晚餐改成-350大卡','晚餐改成350大卡，金额改为十块'):
            self.assertFalse((post(request(text,a)) or {}).get('undoable'),text)
        self.assertFalse(post(request(FIX))['undoable'])
        ledger.change_status(old['ledger']['id'],'delete',ledger.Revision(revision=1))
        self.assertFalse(post(request(FIX,a))['undoable'])
        self.check(400,0)

    def test_ledger_conflict_rolls_back_both(self):
        a=request(MEAL)
        original=post(a)
        prior=self.summary()['entries']
        row=ledger.find(chat.CoreStore(),original['ledger']['id'])
        fields={k:row[k] for k in ledger.Entry.model_fields}
        fields['amount']='10.00'
        ledger.create(ledger.Create(**fields,token='r20-conflict-receipt'))
        result=post(request(FIX,a))
        self.assertFalse(result['undoable'],result)
        self.assertEqual(self.summary()['entries'],prior)
        self.check(400,1800)

    def test_concurrent_revisions_and_stale_undo(self):
        a=request(MEAL)
        post(a)
        jobs=[request(FIX,a),request('晚餐更正为320大卡，实付9元',a)]
        with ThreadPoolExecutor(2) as pool:
            results=[f.result() for f in [pool.submit(copy_context().run,post,t) for t in jobs]]
        self.assertEqual(sum(int(x['undoable']) for x in results),1)
        i=next(i for i,x in enumerate(results) if x['undoable'])
        ref=results[i]['ledger']
        ledger.change_status(ref['id'],'delete',ledger.Revision(revision=ref['revision']))
        with self.assertRaises(HTTPException):chat.undo(jobs[i]['id'])
        self.check([350,320][i],0)

    def test_authorization(self):
        first=request(MEAL)
        post(first)
        self.enable('ledger',agent=False)
        self.assertFalse(post(request(FIX,first))['undoable'])
        for args in [dict(permission='confirm'),dict(team_space='team'),dict(skill='untrusted')]:
            task=request(FIX,first)
            task['input'].update(args)
            self.assertIsNone(post(task))
        self.check(400,800)

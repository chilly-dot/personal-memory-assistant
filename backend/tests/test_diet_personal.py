"""Test local personalization without sharing account history with a model."""
import unittest
from datetime import timedelta
from unittest.mock import patch

from backend.tests import test_chat_corrections as base
from backend.tests.test_chat_records import chat,request,post,diet,ledger


class Personal(unittest.TestCase):
    enable=base.Corrections.enable
    summary=base.Corrections.summary

    def setUp(self):
        base.Corrections.setUp(self)
        self.now=chat.local_now()

    def send(self,ago,text):
        task=request(text)
        with patch.object(chat,'local_now',return_value=self.now-timedelta(days=ago)):
            result=post(task)
        return task,result

    def seed(self,ago,text):
        task,result=self.send(ago,text)
        self.assertTrue(result and result.get('undoable'),(text,result))
        return task,result

    def test_explicit_item_history_and_provenance(self):
        for d in (3,1):
            self.seed(d,'午餐米村拌饭吃了一份照烧鸡腿肉310大卡')
        task,result=self.seed(0,'午餐米村拌饭吃了两份照烧鸡腿肉')
        self.assertIn('个人历史估算',str(result['lines']))
        self.assertEqual(self.summary()['totals']['kcal'],620)
        self.assertEqual(self.pc.get('/api/diet/day', params={'day':self.day}).json()['entries'][0]['energy']['source'],'personal')
        self.assertIn('个人历史估算',self.pc.get('/api/diet/export.csv', params={'end':self.day}).content.decode('utf-8-sig'))
        from backend import diet_backup
        diet_backup.validate(diet_backup.export_bytes()[0])
        chat.undo(task['id'])
        self.seed(0,'午餐米村拌饭吃了一份照烧鸡腿肉280大卡')
        self.assertEqual(self.summary()['totals']['kcal'],280)

    def test_scope_isolation(self):
        for d in (5,4,3):
            self.seed(d,'午餐米村拌饭吃了一份香辣鱿鱼330大卡')
        for text in ['午餐肯德基吃了一份香辣鱿鱼','晚餐米村拌饭吃了一份香辣鱿鱼','午餐吃了一份香辣鱿鱼',
                     '午餐米村拌饭吃了一碗香辣鱿鱼','午餐米村拌饭吃了100克香辣鱿鱼']:
            self.assertFalse((self.send(0,text)[1] or {}).get('undoable'),text)
        self.seed(0,'午餐米村拌饭吃了香辣鱿鱼')
        self.assertEqual(self.summary()['totals']['kcal'],330)

    def test_fixed_first(self):
        for d in (2,1):self.seed(d,'午餐米村拌饭一份香辣鱿鱼330大卡')
        diet.diet_store.save_food(diet.FoodInput(brand='米村拌饭',name='香辣鱿鱼',basis='serving',kcal=288))
        self.seed(0,'午餐米村拌饭一份香辣鱿鱼')
        self.assertEqual(self.summary()['totals']['kcal'],288)

    def test_corrections_and_undo(self):
        for d in (3,1):
            task,result=self.seed(d,'午餐吃了一碗米饭')
            fixed=request('刚才午餐米饭改成200大卡',task)
            self.assertTrue(post(fixed)['undoable'])
        used,_=self.seed(0,'午餐吃了一碗米饭')
        self.assertEqual(self.summary()['totals']['kcal'],200)
        chat.undo(used['id'])
        chat.undo(fixed['id'])
        self.seed(0,'午餐吃了一碗米饭')
        self.assertEqual(self.summary()['totals']['kcal'],174)

    def test_grams_and_habit(self):
        for d in (5,3,1):self.seed(d,'晚餐吃了180克米饭')
        task,result=self.seed(0,'晚餐吃了米饭')
        self.assertIn('沿用常吃份量',str(result['lines']))
        self.assertEqual(self.summary()['entries'][0]['amount'],180)
        chat.undo(task['id'])
        self.seed(0,'晚餐吃了90克米饭')
        self.assertEqual(self.summary()['entries'][0]['amount'],90)

    def test_grams_scaled(self):
        self.seed(3,'晚餐100克烤鱼200大卡')
        self.seed(1,'晚餐150克烤鱼300大卡')
        self.seed(0,'晚餐吃了250克烤鱼')
        self.assertEqual(self.summary()['totals']['kcal'],500)

    def test_reject_unstable_approximate_and_expired(self):
        for meal in ('早餐','午餐','晚餐','加餐'):
            for d in (2,1):
                age=100+d if meal=='早餐' else d
                qty='大约' if meal=='午餐' else ''
                kcal=400 if d==2 and meal=='晚餐' else 260
                text=f'{meal}一份烤鱼{qty}{kcal}大卡'
                if meal=='加餐':text='加餐烤鱼和米饭合计500大卡'
                self.seed(age,text)
            self.assertFalse((self.send(0,meal+'一份烤鱼')[1] or {}).get('undoable'),meal)

    def test_no_feedback_loop(self):
        old,_=self.seed(6,'早餐一份烤鱼300大卡')
        self.seed(4,'早餐一份烤鱼300大卡')
        self.seed(2,'早餐一份烤鱼')
        chat.undo(old['id'])
        self.assertFalse(self.send(0,'早餐一份烤鱼')[1]['undoable'])

    def test_same_as_yesterday_and_undo(self):
        self.seed(1,'早餐吃了两个鸡蛋，花了8元')
        task,result=self.seed(0,'今天早餐和昨天一样')
        self.assertIn('未复制支出',str(result))
        self.assertEqual(self.summary()['totals']['kcal'],155)
        self.assertEqual(len(chat.CoreStore().read(ledger.BOOK)),1)
        self.assertFalse(self.send(0,'早餐跟昨天一样')[1]['undoable'])
        chat.undo(task['id'])
        self.assertEqual(self.summary()['totals']['kcal'],0)

    def test_repeat_only_new_charge(self):
        self.seed(1,'午餐米村拌饭一份香辣鱿鱼330大卡，花了26元')
        task,result=self.seed(0,'今天午餐跟昨天一样，花了19元')
        row=ledger.find(chat.CoreStore(),result['ledger']['id'])
        self.assertEqual((row['day'],row['amount'],row['merchant']),(self.day,'19.00','米村拌饭'))
        self.assertEqual(self.summary()['totals']['kcal'],330)
        chat.undo(task['id'])
        self.assertEqual(self.summary()['totals']['kcal'],0)

    def test_legacy_grams(self):
        for day in (2,1):
            _,saved=self.seed(day,'午餐150克烤鱼300大卡')
            with diet.diet_store.transaction() as db:
                row=diet.diet_store.one(db,'diet_entries',saved['entries'][0]['id'])
                row.pop('reported')
                diet.diet_store.put(db,'diet_entries',row)
        self.seed(0,'午餐吃了200克烤鱼')
        self.assertEqual(self.summary()['totals']['kcal'],400)

    def test_habit_needs_consistency(self):
        for d in (6,4):self.seed(d,'早餐两个鸡蛋')
        self.assertFalse(self.send(0,'早餐老样子')[1]['undoable'])
        self.seed(2,'早餐两个鸡蛋')
        t,r=self.seed(0,'早餐还是老样子')
        self.assertEqual(self.summary()['totals']['kcal'],155)
        chat.undo(t['id'])
        self.seed(1,'早餐一碗米饭')
        self.assertFalse(self.send(0,'早餐照旧')[1]['undoable'])

    def test_same_shop_and_price(self):
        for day in (4,2,1):
            self.seed(day,'午饭米村拌饭一份香辣鱿鱼330大卡')
        action,reply=self.seed(0,'午饭还是昨天那家，来一份香辣鱿鱼，花了26元')
        self.assertEqual(self.summary()['totals']['kcal'],330)
        bill=ledger.find(chat.CoreStore(),reply['ledger']['id'])
        self.assertEqual((bill['day'],bill['merchant'],bill['amount']),(self.day,'米村拌饭','26.00'))
        chat.undo(action['id'])
        self.seed(0,'今天午餐老地方，吃了一份香辣鱿鱼')
        self.assertEqual(self.summary()['entries'][0]['food']['brand'],'米村拌饭')

    def test_mixed_shop_does_not_guess(self):
        self.seed(1,'午餐米村拌饭一份香辣鱿鱼330大卡')
        self.seed(1,'午餐肯德基一份炸鸡280大卡')
        self.assertFalse(self.send(0,'午饭还是昨天那家，来一份香辣鱿鱼，花了26元')[1]['undoable'])
        self.assertEqual(self.summary()['entries'],[])
        self.assertFalse(chat.CoreStore().read(ledger.BOOK))

    def test_meal_replay_rolls_back_if_partial(self):
        self.seed(1,'午餐一碗米饭和两个鸡蛋')
        self.seed(0,'午餐一碗米饭')
        self.assertFalse(self.send(0,'午餐跟昨天一样')[1]['undoable'])
        self.assertEqual(self.summary()['totals']['kcal'],174)

    def test_weekly(self):
        for d in (3,1):
            self.seed(d,'午餐一碗米饭')
            day=(self.now-timedelta(days=d)).date()
            diet.diet_store.save_weight(diet.WeightInput(day=day,weight_kg=70+d))
            if d==1:diet.diet_store.set_day(str(day),diet.DayInput(kind='training',expected_revision=1))
        report=post(request('最近一周我的饮食有什么问题？'))
        for word in ('实测 2 天','-2.0 kg','训练日 1 天','休息日 1 天','常吃菜品'):
            self.assertIn(word,str(report))

    def test_no_replay_without_explicit_instruction(self):
        self.seed(1,'午餐一个鸡蛋')
        for text in ('午餐和昨天一样吗？','不要记录午餐老样子','明天午餐和昨天一样','朋友午餐照旧'):
            self.assertFalse((post(request(text)) or {}).get('undoable'))
        self.assertFalse(self.summary()['entries'])

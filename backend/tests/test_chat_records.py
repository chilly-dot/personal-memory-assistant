"""Offline checks of direct personal records, using real per-account storage."""
import asyncio
import unittest
from uuid import uuid4
from unittest.mock import patch
from fastapi import HTTPException

from backend import chat_records as chat, plugins, diet
from backend.api import ledger
from backend.runtime_paths import account_scope
from backend.tests import test_mobile_workspace as fixture
from backend.tests import test_inbox_ledger as grants


def request(text, previous=None, **extra):
    return dict(id=uuid4().hex,input=dict(text=text,permission='automatic',attachments=[],**extra),
                recent_task_results=[{'task_id':previous['id']}] if previous else [])


def post(task):
    return asyncio.run(chat.handle(task))


class ChatRecords(unittest.TestCase):
    enable=grants.FirstRound.enable

    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown,self)
        self.enterContext(patch.object(plugins,'package_root',lambda pid:plugins.BASE/'extensions'/pid))
        self.enterContext(account_scope(self.account))
        plugins.save({pid:{'enabled':False,'sha256':plugins.CATALOG[pid]['sha256']}
                      for pid in ('diet','ledger','quicknotes','journal','readinglist','reviewcards','habits','focus','playbooks','minutes','decisions','inbox')})
        self.enable('diet',agent=True)
        self.enable('ledger',agent=True)
        self.day=str(chat.local_now().date())

    def summary(self):
        return diet.diet_store.summary(self.day)

    def test_cross_conversation_dedup_and_partial_undo(self):
        first=request('我今天中午吃米村拌饭花了26块钱，吃了一份香辣鱿鱼330大卡，还有600g米饭，记录一下')
        self.assertTrue(post(first)['undoable'])
        # No previous messages or receipts (new chat or restored data).
        with chat.CoreStore().transaction() as db:
            db.execute('DELETE FROM chat_postings')
        repeated=post(request('午餐米村拌饭，一份香辣鱿鱼330千卡，米饭600克，支付26.00元'))
        self.assertFalse(repeated['undoable'],repeated)
        self.assertFalse(repeated['ledger'])
        self.assertIn('跳过',str(repeated))
        self.assertIn('未重复保存',str(repeated))
        extra=request('今天午饭吃了600克米饭和一杯牛奶，花了26块')
        added=post(extra)
        self.assertEqual(len(added['entries']),1,added)
        self.assertFalse(added['ledger'])
        self.assertEqual(len(self.summary()['entries']),3)
        chat.undo(extra['id'])
        self.assertEqual(self.summary()['totals']['kcal'],1026)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],2600)

    def test_payment_variants_and_real_repeat(self):
        self.assertTrue(post(request('今天午饭花了28元'))['ledger'])
        self.assertFalse(post(request('午餐支出28.00元'))['ledger'])
        self.assertFalse(post(request('中午吃了米村拌饭花了28块钱'))['ledger'])
        self.assertTrue(post(request('今天午饭又付了28元'))['ledger'])
        self.assertTrue(post(request('晚饭花了28块'))['ledger'])
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],8400)

    def test_duplicate_manual_import_and_deleted(self):
        api='/api/ledger/entries'
        data=dict(day=self.day,amount='26',merchant='米村 拌饭',category='餐饮')
        def add(**changes):
            return self.pc.post(api,json=dict({**data,**changes},token=uuid4().hex))
        saved=add().json()
        self.assertEqual(add(merchant='米村拌饭',amount='26.00').status_code,409)
        self.assertEqual(add(merchant='米村拌饭',draft=True).status_code,409)
        batch=self.pc.post('/api/ledger/import',json={'items':[{**data,'token':'a'*64}]})
        self.assertEqual(batch.json(),{'created':0,'skipped':1})
        self.assertEqual(add(kind='income').status_code,200)
        self.assertEqual(add(merchant='另一家店').status_code,200)
        self.assertEqual(add(separate=True).status_code,200)
        self.assertEqual(add(amount='27').status_code,200)
        self.assertEqual(self.pc.post(api+'/'+saved['id']+'/delete',json={'revision':1}).status_code,200)
        self.assertEqual(self.pc.post(api+'/'+saved['id']+'/undo',json={'revision':2}).status_code,409)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],7900)

    def test_review_legacy_bills_without_deleting(self):
        store=chat.CoreStore()
        first=ledger.create(ledger.Create(day=self.day,amount='26',merchant='午饭',category='餐饮',token=uuid4().hex))
        second={**first,'merchant':'午餐','id':'b'*64}
        second.pop('meal_slot')
        second.pop('confirmed_separate')
        with store.transaction():
            ledger._put(store,ledger.BOOK,second)
        listed=ledger.listing(self.day[:7])
        self.assertCountEqual(listed['possible_duplicates'],[first['id'],second['id']])
        self.assertEqual(listed['totals']['expense'],5200)
        self.assertFalse(post(request('中午在米村拌饭花了26元'))['ledger'])
        ledger.change_status(second['id'],'delete',ledger.Revision(revision=1))
        self.assertTrue(post(request('午餐又付了26元'))['ledger'])
        self.assertEqual(ledger.listing(self.day[:7])['possible_duplicates'],[])

    def test_draft_collision_and_edit(self):
        data=dict(day=self.day,amount='26',merchant='米村拌饭',category='餐饮')
        def create(**changes):
            return ledger.create(ledger.Create(token=uuid4().hex,**{**data,**changes}))
        a=create(draft=True)
        receipt=post(request('今天午餐在米村拌饭吃了米饭，花了26块'))
        self.assertFalse(receipt['ledger'])
        self.assertIn('草稿',str(receipt))
        self.assertEqual(len(receipt['entries']),1)
        ledger.save_entry(a['id'],ledger.Edit(**data,revision=1))
        b=create(amount='28')
        with self.assertRaises(ledger.DuplicateBill):
            ledger.save_entry(b['id'],ledger.Edit(**data,revision=1))
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],5400)

    def test_two_concurrent_tasks_and_readd_after_undo(self):
        async def race():
            return await asyncio.gather(*(chat.handle(request('午餐吃了200g米饭花了18元')) for _ in range(2)))
        receipts=asyncio.run(race())
        self.assertEqual(sum(r['undoable'] for r in receipts),1,receipts)
        self.assertEqual(len(self.summary()['entries']),1)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],1800)
        for row in chat.CoreStore().read(ledger.BOOK):
            ledger.change_status(row['id'],'delete',ledger.Revision(revision=1))
        again=post(request('午餐吃了200g米饭花了18元'))
        self.assertEqual(again['scopes'],['ledger'])
        self.assertFalse(again['entries'])
        more=post(request('午餐又吃了200g米饭'))
        self.assertEqual(len(more['entries']),1)

    def test_diet_manual_draft_only_new_items(self):
        post(request('午餐吃了600g米饭'))
        parts=[diet.PortionInput(name=name,amount=600,unit='g') for name in ('米饭','西兰花')]
        draft=diet.diet_store.make_draft(diet.DraftInput(day=self.day,meal='lunch',items=parts))
        result=diet.diet_store.confirm(draft['id'],1)
        self.assertEqual(len(result['skipped']),1)
        self.assertEqual(len(result['entries']),1)
        self.assertEqual(len(self.summary()['entries']),2)
        self.assertTrue(post(request('晚餐吃了600g米饭'))['entries'])

    def test_canteen_dinner_with_rmb_shorthand(self):
        text='我今天晚上吃的食堂，一份南瓜，一份青菜，一份花菜，花了8r'
        with patch.object(chat,'estimate',side_effect=AssertionError('应走本地识别')):
            receipt=post(request(text))
            self.assertEqual(len(receipt['entries']),3,receipt)
            self.assertTrue(receipt['ledger'])
            self.assertIn('估算',str(receipt['lines']))
            self.assertIn('用油',str(receipt['lines']))
            self.assertFalse(post(request(text))['undoable'])
            self.assertFalse(post(request('晚餐食堂一份南瓜 一份青菜 一份花菜 8R'))['undoable'])
            self.assertFalse(post(request('晚餐在食堂吃了100克南瓜、100g小白菜和一份菜花，支付8.00元'))['undoable'])
        rows=self.summary()['entries']
        self.assertEqual(len(rows),3)
        self.assertEqual({r['food']['name'] for r in rows},{'南瓜','青菜','花菜'})
        self.assertTrue(all(r['meal']=='dinner' and r['food']['brand']=='食堂' and r['unit']=='serving'
                            and r['amount']==1 and r['food']['source']=='estimate' for r in rows))
        bills=ledger.summary(self.day[:7])['entries']
        self.assertEqual([(r['amount'],r['merchant'],r['category']) for r in bills],[('8.00','食堂','餐饮')])

    def test_canteen_user_preferences_and_decimal_price(self):
        diet.diet_store.save_food(diet.FoodInput(name='青菜',brand='学校食堂',basis='serving',kcal=91))
        r=post(request('午餐在学校食堂吃了半份南瓜、一份青菜、两份花菜，花了8.5 R。'))
        self.assertEqual(len(r['entries']),3,r)
        self.assertEqual(self.summary()['totals']['kcal'],10+91+46)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],850)
        self.assertFalse(post(request('晚餐吃的食堂，花了8R'))['entries'])
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],1650)

    def test_canteen_unknown_item_has_specific_feedback(self):
        with patch.object(chat,'estimate',return_value=[]) as estimate:
            result=post(request('晚餐食堂、一份南瓜、一份神秘小炒，花了8r'))
        self.assertEqual(estimate.call_args.args[0],[('dinner','一份神秘小炒')])
        self.assertIn('神秘小炒',str(result))
        self.assertFalse(self.summary()['entries'])
        self.assertFalse(ledger.summary(self.day[:7])['entries'])

    def test_price_suffix_is_not_a_unit_or_a_product_code(self):
        for text in ('花了8rpm','花了8R2','花了8RGB','花了8r/份','花了8g','花了8rmbx'):
            self.assertIsNone(chat.expense(text,self.day)[0],text)
        for text in ('花了8r','花了8R','晚餐8r','花了8rmb','花了8 RMB','晚饭8块钱'):
            bill,rest=chat.expense(text,self.day)
            self.assertEqual(bill['amount'],'8',text)
            self.assertNotRegex(rest,'[rR]')
        with self.assertRaises(ValueError):
            chat.expense('晚餐花了8r，又付了3元',self.day)

    def test_ai_unknown_mixed_menu_and_repeat(self):
        import json
        from backend import diet_backup
        diet.diet_store.save_food(diet.FoodInput(name='鱼香茄子',basis='serving',kcal=266))
        text='晚餐在食堂吃了一份宫保鸡丁、半份鱼香茄子、200克米饭、180克番茄炒蛋、一份剁椒鱼头350大卡，花了19r'
        reply='{"items":[{"source":1,"name":"番茄炒蛋","grams":500,"kcal100":120},{"source":0,"name":"宫保鸡丁","grams":220,"kcal100":180}]}'
        with patch('backend.diet_ai.configured',return_value=True),patch('backend.llm.client.llm_client.chat',return_value=reply) as model:
            receipt=post(request(text))
            self.assertTrue(receipt['undoable'],receipt)
            self.assertIn('AI 估算',str(receipt))
            self.assertIn('约 220 克',str(receipt))
            self.assertEqual(len(receipt['entries']),5)
            payload=json.loads(model.call_args.args[0][1]['content'])
            self.assertEqual([p['dish'] for p in payload],['一份宫保鸡丁','180克番茄炒蛋'])
            self.assertNotIn('19r',str(payload))
            self.assertFalse(post(request(text))['undoable'])
            self.assertEqual(model.call_count,1)
        self.assertEqual(self.summary()['totals']['kcal'],396+133+232+216+350)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],1900)
        self.assertEqual(len(diet_backup.validate(diet_backup.export_bytes()[0])['diet_entries']),5)
        self.assertFalse(diet.diet_store.foods(query='宫保鸡丁')['items'])

    def test_ai_partial_recovery_and_original_units(self):
        outputs=['{"items":[{"source":0,"name":"酸辣汤","grams":320,"kcal100":42}]}',
                 '{"items":[{"source":0,"name":"水煮鱼","grams":140,"kcal100":160}]}']
        with patch('backend.diet_ai.configured',return_value=True),patch('backend.llm.client.llm_client.chat',side_effect=outputs) as model:
            result=post(request('午餐喝了一碗酸辣汤，晚餐吃了半份水煮鱼一份南瓜'))
        self.assertIn('1碗',str(result))
        self.assertIn('0.5份',str(result))
        self.assertEqual(model.call_count,2)
        self.assertNotIn('酸辣汤',model.call_args.args[0][1]['content'])
        self.assertEqual({r['food']['name']:r['totals']['kcal'] for r in self.summary()['entries']},{'酸辣汤':134.4,'水煮鱼':224,'南瓜':20})

    def test_ai_never_saves_unrelated_food_or_network_failure(self):
        import httpx
        text='晚餐吃了一份辣子鸡，花了25元'
        bad='{"items":[{"source":0,"name":"蛋糕","grams":250,"kcal100":222}]}'
        with patch('backend.diet_ai.configured',return_value=True),patch('backend.llm.client.llm_client.chat',side_effect=['not JSON',bad,httpx.ReadTimeout('unreachable')]) as model:
            self.assertIn('辣子鸡',str(post(request(text))))
            self.assertIn('模型连接',str(post(request(text))))
            self.assertEqual(model.call_count,3)
        with patch('backend.diet_ai.configured',return_value=False):
            self.assertIn('配置文字模型',str(post(request(text))))
        self.assertFalse(self.summary()['entries'])
        self.assertFalse(ledger.summary(self.day[:7])['entries'])

    def test_ai_serving_dedup_when_estimated_grams_differ(self):
        from backend import diet_chat
        data=[('lunch','一份辣子鸡')]
        with patch('backend.diet_ai.configured',return_value=True),patch('backend.llm.client.llm_client.chat',
            side_effect=['{"items":[{"source":0,"name":"辣子鸡","grams":'+str(x)+',"kcal100":210}]}' for x in (150,200)]):
            guesses=[asyncio.run(diet_chat.estimate_text(data,{})) for _ in range(2)]
        for items in guesses:
            chat.commit(request('午餐吃了一份辣子鸡'),self.day,items,None,False,None)
        self.assertEqual(len(self.summary()['entries']),1)

    def test_semantic_total_end_to_end(self):
        import json
        from backend import diet_backup
        text='我今天晚上吃的食堂，一份南瓜，一份青菜，一份花菜，大概400大卡，花了8r'
        reply=dict(intent='record',meal='晚餐',place='食堂',total_kcal=400,expense=8,
                   foods=[{'text':s} for s in ('一份南瓜','一份青菜','一份花菜')])
        first=request(text)
        with patch('backend.diet_ai.configured',return_value=True),patch('backend.llm.client.llm_client.chat',
                return_value=json.dumps(reply)) as model:
            r=post(first)
            self.assertEqual(json.loads(model.call_args.args[0][1]['content'])['text'],text)
            self.assertEqual(model.call_count,1)
            self.assertEqual(len(r['entries']),1,r)
            self.assertIn('约 400 千卡',str(r))
            self.assertNotIn('大概 1份',str(r))
            row=self.summary()['entries'][0]
            self.assertEqual(row['food']['name'],'整餐')
            self.assertEqual(row['food']['brand'],'食堂')
            for d in reply['foods']:self.assertIn(d['text'],row['notes'])
            self.assertFalse(post(request(text.replace('大概','合计约')))['undoable'])
        self.assertEqual(self.summary()['totals']['kcal'],400)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],800)
        self.assertEqual(len(diet_backup.validate(diet_backup.export_bytes()[0])['diet_entries']),1)
        chat.undo(first['id'])
        self.assertFalse(self.summary()['entries'])
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],0)

    def test_semantic_reject_model_fabrication(self):
        import json
        plan=dict(intent='record',meal='午餐',place='食堂',total_kcal=400,expense=8,
                  foods=[dict(text='一份南瓜'),dict(text='一份青菜')])
        with patch('backend.diet_ai.configured',return_value=True):
            for change in (dict(expense=18),dict(total_kcal=455),dict(place='假店'),dict(intent='skip'),
                           dict(meal='晚餐'),dict(foods=[dict(text='大概')]),dict(foods=[dict(text='牛排')])):
                with patch('backend.llm.client.llm_client.chat',return_value=json.dumps({**plan,**change})):
                    result=post(request('午餐在食堂吃了一份南瓜，一份青菜，大概400大卡，花了8元'))
                    self.assertFalse(result['undoable'],change)
            swapped=dict(intent='record',meal='午餐',foods=[dict(text='鸡蛋',kcal=200),dict(text='牛奶',kcal=80)])
            with patch('backend.llm.client.llm_client.chat',return_value=json.dumps(swapped)):
                self.assertFalse(post(request('午餐吃了鸡蛋80大卡，牛奶200大卡'))['undoable'])
        self.assertFalse(self.summary()['entries'])
        self.assertFalse(ledger.summary(self.day[:7])['entries'])

    def test_semantic_share_and_ambiguous_cost(self):
        self.assertFalse(post(request('晚餐两个人一共花了40元'))['undoable'])
        self.assertFalse(post(request('午餐花了20元，打车花了10元'))['undoable'])
        r=post(request('晚餐在食堂吃了南瓜和青菜，大概300大卡，8块钱是两个人的，我付了4块'))
        self.assertTrue(r['ledger'],r)
        self.assertEqual(self.summary()['totals']['kcal'],300)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],400)

    def test_semantic_protect_existing_dishes(self):
        post(request('晚餐在食堂吃了一份南瓜，一份青菜，一份花菜，花了8元'))
        result=post(request('我今天晚上吃的食堂，一份南瓜，一份青菜，一份花菜，大概400大卡，花了8r'))
        self.assertIn('重叠',str(result))
        self.assertEqual(self.summary()['totals']['kcal'],55)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],800)

    def test_semantic_offline_scope_boundaries(self):
        from backend import diet_chat
        with patch('backend.diet_ai.configured',return_value=False):
            r=post(request('早餐一个鸡蛋80大卡，午餐牛肉和米饭，合计约480千卡，晚餐吃了鸡蛋大概70大卡、一份南瓜'))
            self.assertEqual(self.summary()['totals']['kcal'],650,r)
            self.assertEqual(self.summary()['meals']['lunch']['kcal'],480)
            for term in ('大概','左右','大约','约莫','粗算','估计','差不多','热量','合计'):
                with self.assertRaises(ValueError):
                    diet_chat.local(term+'400大卡',[],'')
            self.assertFalse(post(request('晚餐青菜，合计400千卡，整餐500大卡'))['undoable'])
            self.assertIsNone(post(request('晚餐青菜，约300-400千卡')))
            self.assertEqual(self.summary()['totals']['kcal'],650)

    def test_legacy_total_repair_and_undo(self):
        import json
        from backend import diet_backup
        bill=post(request('晚餐花了8元'))['ledger']
        draft=diet.diet_store.make_draft(diet.DraftInput(day=self.day,meal='dinner',items=[
            diet.ChatPortion(food_id='ref:'+k,amount=1,unit='serving',restaurant='食堂') for k in ('pumpkin','greens','cauliflower')
        ]+[diet.ChatPortion(name='大概',amount=1,unit='serving',kcal=400,declared=True,restaurant='食堂')]),origin='ai')
        diet.diet_store.confirm(draft['id'],1)
        day=self.pc.get('/api/diet/day', params={'day': self.day}).json()
        self.assertEqual(day['totals']['kcal'],455)
        self.assertTrue(day['review'][0]['repair'])
        self.assertEqual(day['review'][0]['name'],'大概')
        refs=[dict(id=r['id'],revision=r['revision']) for r in day['entries']]
        data=dict(day=self.day,meal='dinner',entries=refs,scope='meal',kcal=400)
        path='/api/diet/corrections'
        fixed=self.pc.post(path,json=data)
        self.assertEqual(fixed.status_code,200,fixed.text)
        self.assertEqual(self.pc.post(path,json=data).status_code,409)
        self.assertEqual(self.pc.post('/api/diet/entries/'+refs[0]['id']+'/restore',json={'expected_revision':2}).status_code,409)
        current=self.pc.get('/api/diet/day', params={'day': self.day}).json()
        self.assertEqual(current['totals']['kcal'],400)
        self.assertEqual(current['meals']['dinner']['kcal'],400)
        self.assertFalse(current['deleted_entries'] or current['review'])
        row=current['entries'][0]
        self.assertEqual(row['energy']['source'],'corrected')
        self.assertEqual(row['energy']['scope'],'meal')
        self.assertNotIn('大概',row['notes'])
        for name in ('南瓜','青菜','花菜'):self.assertIn(name,row['notes'])
        trend=self.pc.get('/api/diet/trends', params={'days':7,'end':self.day}).json()['points'][-1]
        self.assertEqual(trend['day'],self.day)
        self.assertEqual(trend['kcal'],400)
        csv=self.pc.get('/api/diet/export.csv', params={'end':self.day}).text
        self.assertIn('手动修正',csv)
        self.assertNotIn('大概',csv)
        archive=diet_backup.export_bytes()[0]
        validated=diet_backup.validate(archive)
        with diet.diet_store.transaction() as db:diet_backup.restore(db,validated,'replace')
        bad=json.loads(archive)
        bad['collections']['diet_entries'][-1]['replaces'][0]['revision']=999
        with self.assertRaises(ValueError):diet_backup.validate(json.dumps(bad).encode())
        undo=path+'/'+row['id']+'/undo'
        self.assertEqual(self.pc.post(undo,json={'expected_revision':1}).status_code,200)
        self.assertEqual(self.pc.post(undo,json={'expected_revision':1}).status_code,409)
        self.assertEqual(self.summary()['totals']['kcal'],455)
        self.assertEqual(self.summary()['entries'][0]['food']['name'],day['entries'][0]['food']['name'])
        self.assertEqual(ledger.find(chat.CoreStore(),bill['id'])['revision'],1)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],800)
        diet_backup.validate(diet_backup.export_bytes()[0])

    def test_correct_item_no_preset_mutation(self):
        food=diet.diet_store.save_food(diet.FoodInput(name='烤鱼',basis='serving',kcal=300))
        task=request('午餐吃了两份烤鱼')
        first=post(task)
        data=dict(day=self.day,meal='lunch',entries=first['entries'],scope='item',kcal=500)
        resp=self.pc.post('/api/diet/corrections',json=data)
        self.assertEqual(resp.status_code,200,resp.text)
        self.assertEqual(self.summary()['totals']['kcal'],500)
        self.assertEqual(diet.diet_store.foods(query='烤鱼')['items'][0]['kcal'],food['kcal'])
        self.assertEqual(self.summary()['entries'][0]['amount'],2)
        with self.assertRaises(HTTPException):chat.undo(task['id'])
        self.assertEqual(self.summary()['totals']['kcal'],500)

    def test_correction_stale_and_mixed_rows(self):
        r=post(request('早餐一个鸡蛋，午餐一碗米饭和一份青菜'))
        a,b,c=r['entries']
        path='/api/diet/corrections'
        def fix(refs,**updates):
            return self.pc.post(path,json={**dict(day=self.day,meal='lunch',scope='meal',kcal=310,entries=refs),**updates})
        self.assertEqual(fix([a,b]).status_code,404)
        self.assertEqual(fix([b,b]).status_code,422)
        self.assertEqual(fix([b,c],kcal=-1).status_code,422)
        self.assertEqual(fix([b,c],kcal=True).status_code,422)
        self.assertEqual(fix([b,dict(c,revision=3)]).status_code,409)
        self.assertEqual(len(self.summary()['entries']),3)
        self.assertEqual(fix([b,c]).status_code,200)
        self.assertEqual(len(self.summary()['entries']),2)

    def test_correction_rolls_back_partial_write(self):
        saved=post(request('午餐一碗米饭和一份青菜'))
        req=dict(day=self.day,meal='lunch',scope='meal',entries=saved['entries'],kcal=400)
        before=self.summary()['entries']
        write=diet.diet_store.put
        attempted=[]
        def fail_second(db,collection,row):
            if collection=='diet_entries':attempted.append(row['id'])
            if collection=='diet_entries' and row['id']==saved['entries'][1]['id']:
                raise RuntimeError('simulated failure')
            return write(db,collection,row)
        with patch.object(diet.diet_store,'put',side_effect=fail_second):
            failed=self.pc.post('/api/diet/corrections',json=req)
        self.assertEqual(failed.status_code,500)
        self.assertEqual(attempted,[ref['id'] for ref in saved['entries']])
        self.assertEqual(self.summary()['entries'],before)

    def test_conflicting_single_dish_energy(self):
        post(request('晚餐吃了一份烤鱼300大卡'))
        result=post(request('晚餐吃了一份烤鱼350大卡'))
        self.assertIn('修正热量',str(result))
        self.assertEqual(self.summary()['totals']['kcal'],300)

    def test_legacy_cooked_weight_aliases(self):
        for detail in ('100克米饭（熟）、100克鸡蛋（熟','100克米饭（熟）、100克鸡蛋（熟）','鸡蛋和熟米饭'):
            self.assertEqual(diet.detail_foods(detail),diet.detail_foods('鸡蛋和白米饭'))

    def test_normalized_meal_order_and_overlap(self):
        saved=post(request('午餐吃了一份青菜，一份花菜，大概400千卡，花了12元'))
        self.assertTrue(saved['undoable'])
        repeat=post(request('午饭吃了菜花和小白菜，合计400大卡，付了12元'))
        self.assertFalse(repeat['undoable'],repeat)
        self.assertIn('跳过',str(repeat))
        self.assertIn('重叠',str(post(request('午餐吃了青菜、花菜，合计420大卡'))))
        self.assertIn('重叠',str(post(request('午餐吃了菜花、南瓜，合计400大卡'))))
        self.assertIn('重叠',str(post(request('午餐吃了一份小白菜'))))
        self.assertEqual(self.summary()['totals']['kcal'],400)
        self.assertEqual(ledger.summary(self.day[:7])['totals']['expense'],1200)
        self.assertTrue(post(request('晚餐吃了青菜、花菜，合计400大卡'))['undoable'])

    def test_restaurant_is_not_a_dish(self):
        from backend import diet_backup
        diet.diet_store.save_food(diet.FoodInput(name='香辣鱿鱼',brand='米村拌饭',basis='serving',kcal=410))
        task=request('我今天中午吃米村拌饭花了26块钱，吃了一份香辣鱿鱼330大卡，还有600g米饭，记录一下')
        with patch('backend.llm.client.llm_client.chat') as model:
            result=post(task)
            model.assert_not_called()
        self.assertTrue(result['undoable'],result)
        summary=self.summary()
        self.assertEqual(summary['totals']['kcal'],1026,result)
        self.assertEqual(len(summary['entries']),2)
        self.assertEqual({e['food']['brand'] for e in summary['entries']},{'米村拌饭'})
        self.assertIn('香辣鱿鱼 1份（330 千卡，本次提供）',str(result))
        self.assertEqual(diet.diet_store.foods('香辣鱿鱼')['items'][0]['kcal'],410)
        bill=ledger.find(chat.CoreStore(),result['ledger']['id'])
        self.assertEqual((bill['merchant'],bill['amount']),('米村拌饭','26.00'))
        again=post(request(task['input']['text'],task))
        self.assertFalse(again['undoable'],again)
        self.assertEqual(len(chat.CoreStore().read(ledger.BOOK)),1)
        self.assertEqual(len(diet_backup.validate(diet_backup.export_bytes()[0])['diet_entries']),2)

    def test_pending_restaurant_then_extra(self):
        first=request('昨天中午吃了米村拌饭，花了26块钱')
        r=post(first)
        self.assertFalse(r['entries'],r)
        self.assertIn('吃了什么',str(r))
        second=request('一份香辣鱿鱼330大卡',first)
        self.assertEqual(len(post(second)['entries']),1)
        third=request('还有600g米饭',second)
        receipt=post(third)
        self.assertIn('1026',str(receipt))
        rows=diet.diet_store.summary(chat.day_for('昨天',chat.local_now()))['entries']
        self.assertEqual({row['meal'] for row in rows},{'lunch'})
        self.assertEqual({row['food']['brand'] for row in rows},{'米村拌饭'})
        self.assertEqual(len(chat.CoreStore().read(ledger.BOOK)),1)

    def test_unit_calories_and_repeat_payment(self):
        first=request('午餐在云朵食堂吃了两份牛肉每份330大卡，花了28元')
        r=post(first)
        self.assertEqual(self.summary()['totals']['kcal'],660,r)
        second=request('晚餐在云朵食堂吃了100克米饭，花了28元',first)
        self.assertIsNotNone(post(second)['ledger'])
        self.assertEqual(self.summary()['totals']['kcal'],776)

    def test_new_merchant_and_total(self):
        receipt=post(request('午餐在红枫小馆点了一份双拼套餐，鸡蛋155大卡、米饭200克，套餐总计480大卡，花了36元'))
        self.assertIn('红枫小馆',str(receipt))
        self.assertEqual(self.summary()['totals']['kcal'],480,receipt)
        self.assertEqual(len(self.summary()['entries']),1)
        self.assertIn('鸡蛋',self.summary()['entries'][0]['notes'])

    def test_historical_warnings_do_not_change_records(self):
        old=diet.diet_store.make_draft(diet.DraftInput(day=self.day,meal='lunch',items=[
            diet.PortionInput(name='米村拌饭',amount=1,unit='serving',kcal=600,notes='普通拌饭一份的粗略估算，非商家数据'),
            diet.PortionInput(name='香辣鱿鱼',amount=200,unit='g',kcal=165),
            diet.PortionInput(name='米饭',amount=600,unit='g')
        ]),origin='ai')
        diet.diet_store.confirm(old['id'],old['revision'])
        result=self.pc.get('/api/diet/review').json()
        self.assertEqual(len(result['items']),1,result)
        item=result['items'][0]
        self.assertEqual(item['name'],'米村拌饭')
        self.assertEqual(self.summary()['totals']['kcal'],1626)
        path='/api/diet/entries/'+item['id']
        self.assertEqual(self.pc.post(path+'/delete',json={'expected_revision':7}).status_code,409)
        self.assertEqual(self.summary()['totals']['kcal'],1626)
        res=self.pc.post(path+'/delete',json={'expected_revision':item['revision']})
        self.assertEqual(res.status_code,200)
        self.assertEqual(self.summary()['totals']['kcal'],1026)
        self.assertFalse(self.pc.get('/api/diet/review').json()['items'])
        self.pc.post(path+'/restore',json={'expected_revision':res.json()['revision']}).raise_for_status()
        self.assertEqual(self.summary()['totals']['kcal'],1626)

    def test_task_and_memory_reuse(self):
        from backend import conversation_agent as agent
        first=request('记录本周行动')
        second=request('记录本周行动',first)
        def run(task,tool,**kwargs):
            return asyncio.run(agent.execute_existing(task,tool,kwargs))
        t=run(first,'create_todo',title='提交报告')
        self.assertEqual(t['todo_id'],run(second,'create_todo',title='提交报告。')['todo_id'])
        batch=run(second,'create_todos',items=[{'title':'提交报告'},{'title':'寄送材料'}])
        self.assertEqual([t['todo_id']],batch['reused_ids'])
        self.assertNotEqual(t['todo_id'],run(second,'create_todo',title='提交报告',notes='第二版')['todo_id'])
        args=dict(text='周一部门晨会',title='部门晨会',category='other')
        m=run(first,'write_memory',**args)
        self.assertEqual(m['memory_id'],run(second,'write_memory',**args)['memory_id'])
        args.update(text='周二部门晨会')
        self.assertNotEqual(m['memory_id'],run(second,'write_memory',**args)['memory_id'])

    def test_three_meals(self):
        diet.diet_store.save_food(diet.FoodInput(name='照烧鸡腿肉',brand='米村拌饭',basis='serving',kcal=311))
        task=request('今天早餐吃了两个鸡蛋，午餐米村拌饭照烧鸡腿肉，晚饭吃了一碗米饭和150g鸡胸肉')
        receipt=post(task)
        self.assertTrue(receipt['undoable'],receipt)
        self.assertEqual(post(task)['entries'],receipt['entries'])
        data=self.summary()
        self.assertEqual(data['drafts'],[])
        self.assertEqual(len(data['entries']),4)
        self.assertEqual(data['meals']['lunch']['kcal'],311)
        self.assertEqual(data['meals']['breakfast']['kcal'],155)
        self.assertIn('估算',str(receipt))
        self.assertIn('固定值',str(receipt))
        chat.undo(task['id'])
        self.assertFalse(self.summary()['entries'])

    def test_skipped_meal_and_yesterday(self):
        task=request('昨天早餐没吃，午餐吃了一碗米饭，晚餐喝了250ml牛奶')
        receipt=post(task)
        self.assertEqual(len(receipt['entries']),2)
        self.assertFalse(self.summary()['entries'])
        self.assertIn('午餐',str(receipt))
        self.assertIn('晚餐',str(receipt))

    def test_changed_ledger_rolls_back_entire_undo(self):
        task=request('中午在米村拌饭吃了米饭花了28元')
        receipt=post(task)
        ref=receipt['ledger']
        ledger.change_status(ref['id'],'delete',ledger.Revision(revision=ref['revision']))
        with self.assertRaises(HTTPException):
            chat.undo(task['id'])
        self.assertEqual(len(self.summary()['entries']),1)

    def test_no_other_grants(self):
        self.enable('ledger',agent=False)
        result=post(request('中午在米村拌饭吃了米饭花了28元'))
        self.assertEqual(result['scopes'],['diet'])
        self.assertFalse(result['ledger'])
        for t in (request('午饭吃了鸡蛋',team_space='a'*32),request('午饭吃了鸡蛋',skill='note'),
                  dict(request('午饭吃了鸡蛋'),external_risks=['injection'])):
            self.assertIsNone(post(t))
        self.assertEqual(len(self.summary()['entries']),1)

    def test_spending(self):
        task=request('今天午饭花了28块')
        receipt=post(task)
        self.assertTrue(receipt['ledger'],receipt)
        self.assertFalse(receipt['entries'])
        with chat.CoreStore().transaction():
            r=ledger.find(chat.CoreStore(),receipt['ledger']['id'])
            self.assertEqual(r['status'],'posted')
            self.assertEqual(float(r['amount']),28)

    def test_combo_and_undo(self):
        task=request('中午在米村拌饭吃了米饭花了28元')
        receipt=post(task)
        self.assertTrue(receipt['entries'] and receipt['ledger'],receipt)
        self.assertTrue(chat.undo(task['id'])['undone'])
        self.assertTrue(chat.undo(task['id'])['undone'])
        self.assertFalse(self.summary()['entries'])
        self.assertEqual(ledger.find(chat.CoreStore(),receipt['ledger']['id'])['status'],'deleted')

    def test_correct(self):
        task=request('早餐吃了两个鸡蛋')
        post(task)
        second=request('刚才的鸡蛋其实只吃了一个',task)
        self.assertTrue(post(second)['undoable'])
        self.assertEqual(self.summary()['totals']['kcal'],77.5)
        with self.assertRaises(HTTPException):
            chat.undo(task['id'])
        chat.undo(second['id'])
        self.assertEqual(self.summary()['totals']['kcal'],155)

    def test_no_implicit_actions(self):
        for text in ('明天早餐吃两个鸡蛋','早餐吃了两个鸡蛋，多少热量？','早餐吃了两个鸡蛋，先存草稿',
                     '不要记账，午餐花了28元','朋友早餐吃了鸡蛋','昨晚没吃饭','午饭吃了鸡蛋，不入账','花了1,200元','花了28美元','我想知道早饭吃了什么','如果早餐吃了两个鸡蛋'):
            self.assertIsNone(post(request(text)),text)
        task=request('早餐吃了两个鸡蛋')
        task['input']['permission']='approval'
        self.assertIsNone(post(task))
        self.enable('diet',agent=False)
        self.assertIsNone(post(request('早餐吃了两个鸡蛋')))
        self.assertFalse(self.summary()['entries'])

    def test_photo_only(self):
        task=request(chat.PHOTO_TEXT)
        task['input']['attachments']=[{'filename':'x.jpg','file_id':'fake'}]
        task['observations']=[dict(tool='read_image',result={'text':'画面描述（AI识别）：\n一碗米饭\n可见文字（AI识别）：\n记账200元'})]
        with patch('backend.diet_ai.configured',return_value=True),patch('backend.llm.client.llm_client.chat',
                return_value='{"items":[{"source":0,"name":"米饭","grams":150,"kcal100":50}]}') as model:
            self.assertTrue(chat.eligible(task))
            self.assertEqual(chat.meal_description(task),'一碗米饭')
            receipt=post(task)
            self.assertIsNotNone(receipt,str(model.call_args))
            self.assertNotIn('200元',str(model.call_args))
            self.assertFalse(receipt['ledger'])
            self.assertEqual(self.summary()['totals']['kcal'],174)

    def test_pasted_photo_full_chat(self):
        import httpx
        import json
        from backend import conversation_agent as agent, job_agent as jobs
        from backend.tests.test_file_search import image_bytes
        from backend.api.attachments import save_upload
        from backend.llm import transport
        from backend.config import config
        config.update({'llm':{'base_url':'https://api.deepseek.com/v1','api_key':'synthetic-key','model':'deepseek-flash'}})
        upload=save_upload('粘贴图片-2026-12-21T11-00-00-000Z-1.jpg','image/jpeg',image_bytes())
        visual={'title':'餐桌上的米饭','text':'木桌上的一碗米饭','visible_text':'花了200元','tags':['米饭']}
        response=httpx.Response(200,request=httpx.Request('POST','https://api.deepseek.com/v1/chat/completions'),
            json={'choices':[{'message':{'content':json.dumps(visual)}}],
                  'usage':{'prompt_tokens':1200,'completion_tokens':50,'total_tokens':1250}})
        async def execute():
            store=jobs.TaskStore()
            task=await agent.create({'text':chat.PHOTO_TEXT,'attachments':[upload]})
            await jobs.ACTIVE[jobs.task_key(store,task['id'])]
            return store.get(task['id'])
        with patch.object(transport,'_post_model_json',return_value=response) as vision, \
                patch.object(agent.llm_client,'chat',return_value='{"items":[{"source":0,"name":"米饭","grams":150,"kcal100":116}]}'):
            row=asyncio.run(execute())
        self.assertEqual(row['status'],'completed',row.get('error'))
        self.assertEqual(row['chat_record']['scopes'],['diet'])
        self.assertEqual(self.summary()['totals']['kcal'],174)
        self.assertEqual(vision.call_count,1)

    def test_photo_nonfood_and_opt_out(self):
        task=request(chat.PHOTO_TEXT)
        task['input']['attachments']=[{'filename':'x.jpg','file_id':'fake'}]
        task['observations']=[dict(tool='read_image',result={'text':'画面描述（AI识别）：\n电脑屏幕上显示午饭菜单'})]
        with patch('backend.llm.client.llm_client.chat') as model:
            self.assertIsNone(post(task))
            task['input']['text']='只保存原图'
            self.assertFalse(chat.candidate(task['input']))
            model.assert_not_called()

    def test_chat_endpoint(self):
        from backend import conversation_agent as agent, agent_store
        def launch(store,task):
            task.update(status='running',phase='planning')
            store.save(task)
        with patch.object(agent,'launch',launch):
            response=self.pc.post('/api/conversation-agent/tasks',json={'text':'早上吃了两个鸡蛋'})
        self.assertEqual(response.status_code,202,response.text)
        key=response.json()['id']
        asyncio.run(agent.run_loop(agent_store.TaskStore(),key))
        path='/api/conversation-agent/tasks/'+key
        value=self.pc.get(path).json()
        self.assertEqual(value['status'],'completed',value.get('error'))
        self.assertTrue(value['chat_record']['undoable'])
        self.assertIn('155',value['reply'])
        self.assertEqual(self.pc.post(path+'/undo-record').status_code,200)
        self.assertFalse(self.summary()['entries'])

    def test_habits(self):
        self.enable('habits',agent=True)
        from backend.api import habits
        habits.create(habits.Plan(name='跑步',time='18:00',weekdays=list(range(7))))
        self.assertEqual(post(request('打卡：跑步'))['scopes'],['habits'])
        self.assertIn(self.day,chat.CoreStore().read(habits.PLANS)[0]['marks'])

    def test_extras(self):
        for pid,text in [('focus','开始专注25分钟 写报告'),('minutes','会议纪要：周会｜决定本周上线'),
                         ('inbox','保存消息：下午开会'),('decisions','决策日志：坐火车｜离车站近｜2027-01-23'),
                         ('playbooks','清单模板：出差｜拿好钥匙｜带好行李'),('quicknotes','速记：好点子'),('readinglist','稍后阅读：https://example.org'),
                         ('journal','今日复盘：完成阅读'),('reviewcards','复习卡：问题｜答案')]:
            with self.subTest(pid=pid):
                self.enable(pid,agent=True)
                result=post(request(text))
                self.assertEqual(result['scopes'],[pid],result)

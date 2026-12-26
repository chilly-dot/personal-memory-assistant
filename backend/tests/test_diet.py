"""Synthetic nutrition domain, account/API and optional-model contract tests."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from pydantic import ValidationError
from backend.diet import (diet_store as store, FoodInput, DraftInput, DraftEdit, PortionInput,
                          ProfileSave, DayInput, EntryEdit, WeightInput, DietError, calculate_targets)
from backend import diet_ai, diet_backup

TODAY=date.today()
from backend.tests.plugin_fixtures import installed_features
setUpModule = installed_features('diet')


class DietTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patch=patch('backend.runtime_paths.ROOT_DATA_DIR',self.root);self.patch.start()
    def tearDown(self): self.patch.stop();self.temp.cleanup()
    def food(self,**kw):
        return store.save_food(FoodInput(name='照烧鸡腿肉',brand='合成测试店',basis='serving',kcal=432,**kw))
    def draft(self,food=None,**kw):
        return store.make_draft(DraftInput(day=TODAY,items=[PortionInput(food_id=(food or self.food())['id'],amount=1,unit='serving')],**kw))
    def profile(self,**kw):
        return store.save_profile(ProfileSave(age=30,sex='male',height_cm=175,weight_kg=75,general_adult_confirmed=True,**kw))
    def test_fixed_food_is_not_overwritten_and_missing_macros_are_unknown(self):
        f=self.food();d=store.make_draft(DraftInput(day=TODAY,items=[PortionInput(food_id=f['id'],amount=.5,unit='serving',kcal=999,protein_g=99)]),origin='ai')
        self.assertEqual(store.summary(TODAY)['totals']['kcal'],0)
        self.assertEqual(d['totals']['kcal'],216);self.assertIsNone(d['totals']['protein_g'])
        store.confirm(d['id'],1);summary=store.summary(TODAY)
        self.assertEqual(summary['totals']['kcal'],216);self.assertEqual(summary['totals']['protein_g_missing'],1)
    def test_confirm_is_atomic_concurrent_and_idempotent(self):
        d=self.draft(client_token='synthetic-token')
        with ThreadPoolExecutor(max_workers=4) as pool:
            values=list(pool.map(lambda _:store.confirm(d['id'],1),range(4)))
        self.assertEqual(len(store.summary(TODAY)['entries']),1)
        self.assertEqual(sum(not v['already_confirmed'] for v in values),1)
        again=self.draft(store.foods()['items'][0],client_token='synthetic-token')
        self.assertEqual(again['id'],d['id'])
    def test_no_partial_confirmation_on_missing_amount(self):
        f=self.food();d=store.make_draft(DraftInput(day=TODAY,items=[PortionInput(food_id=f['id'],amount=1,unit='serving'),PortionInput(name='未填写食物',kcal=100)]))
        with self.assertRaises(DietError):store.confirm(d['id'],1)
        self.assertEqual(store.summary(TODAY)['entries'],[])
        self.assertEqual(store.summary(TODAY)['drafts'][0]['revision'],1)
    def test_food_changes_preserve_history_but_invalidate_pending_snapshot(self):
        f=self.food();d=self.draft(f);entry=store.confirm(d['id'],1)['entries'][0];pending=self.draft(f)
        updated=store.save_food(FoodInput(name=f['name'],brand=f['brand'],basis='serving',kcal=500),f['id'],1)
        self.assertEqual(store.summary(TODAY)['totals']['kcal'],432)
        with self.assertRaises(DietError):store.confirm(pending['id'],1)
        edited=store.entry(entry['id'],EntryEdit(amount=2,unit='serving',meal='dinner',expected_revision=1),1)
        self.assertEqual(edited['totals']['kcal'],864)
        self.assertEqual(edited['food']['revision'],1)
        with self.assertRaises(DietError):store.archive_food(updated['id'],1)
    def test_archive_restore_and_reversible_entry_delete(self):
        f=self.food();e=store.confirm(self.draft(f)['id'],1)['entries'][0]
        archived=store.archive_food(f['id'],1)
        self.assertNotIn(f['id'],[v['id'] for v in store.foods()['items']])
        self.assertEqual(store.summary(TODAY)['totals']['kcal'],432)
        store.archive_food(f['id'],archived['revision'],True)
        deleted=store.entry(e['id'],expected=1,deleted=True);self.assertEqual(store.summary(TODAY)['totals']['kcal'],0)
        store.entry(e['id'],expected=deleted['revision'],deleted=False);self.assertEqual(store.summary(TODAY)['totals']['kcal'],432)
    def test_serving_conversion_and_decimal_rounding(self):
        f=self.food(serving_grams=125)
        d=store.make_draft(DraftInput(day=TODAY,items=[PortionInput(food_id=f['id'],amount=62.5,unit='g')]))
        self.assertEqual(d['totals']['kcal'],216)
        f2=self.food()
        with self.assertRaises(DietError):store.make_draft(DraftInput(day=TODAY,items=[PortionInput(food_id=f2['id'],amount=100,unit='g')]))
    def test_revision_idempotency_key_and_discard_conflicts(self):
        f=self.food();d=self.draft(f,client_token='abcdefgh')
        with self.assertRaises(DietError):store.make_draft(DraftInput(day=TODAY,items=[PortionInput(food_id=f['id'],amount=2,unit='serving')],client_token='abcdefgh'))
        store.discard_draft(d['id'],1)
        with self.assertRaises(DietError):store.confirm(d['id'],2)
        self.assertFalse(store.summary(TODAY)['drafts'])
    def test_targets_and_snapshot_do_not_rewrite_history(self):
        p=self.profile();self.assertEqual(p['targets']['ree_kcal'],1699)
        self.assertGreater(p['targets']['training']['kcal'],p['targets']['rest']['kcal'])
        old=store.set_day(TODAY,DayInput(kind='training'))
        store.save_profile(ProfileSave(age=30,sex='male',height_cm=175,weight_kg=80,general_adult_confirmed=True,expected_revision=1))
        self.assertEqual(store.summary(TODAY)['plan']['target'],old['target'])
        new=store.set_day(TODAY,DayInput(kind='training',expected_revision=1))
        self.assertGreater(new['target']['kcal'],old['target']['kcal'])
        with self.assertRaises(DietError):store.set_day(TODAY,DayInput(kind='rest',expected_revision=1))
    def test_automatic_targets_require_eligibility(self):
        p=dict(age=30,sex='female',height_cm=170,weight_kg=50)
        self.assertFalse(calculate_targets(p)['available'])
        self.assertFalse(calculate_targets({**p,'general_adult_confirmed':True})['available'])
        with self.assertRaises(ValidationError):ProfileSave(**{**p,'protein_percent':35,'fat_percent':35})
    def test_actual_weight_and_seven_natural_days_without_zero_fill(self):
        for offset,kg in [(8,90),(6,80),(0,76)]:store.save_weight(WeightInput(day=TODAY-timedelta(days=offset),weight_kg=kg))
        with self.assertRaises(DietError):store.save_weight(WeightInput(day=TODAY+timedelta(days=1),weight_kg=70))
        tr=store.trends(TODAY,7);point=tr['points'][-1]
        self.assertEqual(point['weight_average_7d'],78);self.assertEqual(point['weight_samples_7d'],2)
        self.assertIsNone(tr['points'][1]['weight_kg']);self.assertIsNone(tr['average_recorded_kcal'])
        self.assertIsNone(tr['points'][1]['kcal'])
    def test_newer_date_range_not_truncated_by_older_rows(self):
        with store.transaction() as db:
            for i in range(12):store.put(db,'diet_weights',{'id':str(i),'day':'2020-01-01','weight_kg':90})
            recent={'id':str(TODAY),'day':str(TODAY),'weight_kg':75};store.put(db,'diet_weights',recent)
            self.assertEqual(store.rows(db,'diet_weights',start=TODAY,end=TODAY,limit=1),[recent])
            with self.assertRaises(DietError):store.rows(db,'diet_weights',limit=1)
    def test_invalid_numbers_and_foreign_identifiers(self):
        for value in [-1,float('inf'),float('nan'),'432',True]:
            with self.assertRaises(ValidationError):FoodInput(name='食物',kcal=value)
        with self.assertRaises(DietError):self.draft({'id':'foreign-food'})
        with self.assertRaises(ValidationError):FoodInput(name='物理不合理',kcal=300,protein_g=90,carb_g=90)
        with self.assertRaises(ValidationError):DraftInput(day='0001-01-01',items=[PortionInput(name='食物')])
    def test_backup_roundtrip_and_invalid_snapshot_rejected(self):
        self.profile();d=self.draft();store.confirm(d['id'],1);store.save_weight(WeightInput(day=TODAY,weight_kg=75))
        raw,count=diet_backup.export_bytes();validated=diet_backup.validate(raw)
        self.assertGreater(count,5)
        with store.transaction() as db:diet_backup.restore(db,validated,'replace')
        self.assertEqual(store.summary(TODAY)['totals']['kcal'],432)
        data=json.loads(raw);data['collections']['diet_entries'][0]['totals']['kcal']=999
        with self.assertRaises(ValueError):diet_backup.validate(json.dumps(data).encode())
        with self.assertRaises(ValueError):
            with store.transaction() as db:
                diet_backup.restore(db,{k:[] for k in validated},'replace')
                raise ValueError('Simulated later core-data failure')
        self.assertEqual(store.summary(TODAY)['totals']['kcal'],432)
    def test_local_text_uses_custom_values_without_paid_calls(self):
        f=self.food()
        with patch.object(diet_ai.llm_client,'chat',AsyncMock(side_effect=AssertionError('No network'))) as call:
            d=asyncio.run(diet_ai.natural_draft(diet_ai.NaturalInput(text='合成测试店照烧鸡腿肉半份，米饭150克',day=TODAY,client_token='local-text-test')))
            self.assertEqual(d['totals']['kcal'],390);self.assertFalse(d['used_ai']);call.assert_not_called()
            again=asyncio.run(diet_ai.natural_draft(diet_ai.NaturalInput(text='合成测试店照烧鸡腿肉半份，米饭150克',day=TODAY,client_token='local-text-test')))
            self.assertEqual(d['id'],again['id'])
    def test_unknown_bowl_is_not_assigned_a_fake_gram_weight(self):
        d=asyncio.run(diet_ai.natural_draft(diet_ai.NaturalInput(text='米饭一碗',day=TODAY)))
        self.assertIsNone(d['items'][0]['amount']);self.assertIsNone(d['totals']['kcal'])
    def test_local_text_rejects_negative_zero_and_excessive_food_count(self):
        for text in ['米饭-100克','米饭0克','米饭20001克','，'.join(['米饭100克']*21)]:
            with self.assertRaises(DietError):asyncio.run(diet_ai.natural_draft(diet_ai.NaturalInput(text=text,day=TODAY)))
        self.assertFalse(store.summary(TODAY)['drafts'])
        self.food();d=asyncio.run(diet_ai.natural_draft(diet_ai.NaturalInput(text='照烧鸡腿肉.5份',day=TODAY)))
        self.assertEqual(d['totals']['kcal'],216)
    def test_agent_long_message_still_roundtrips_in_backup(self):
        f=self.food();store.make_draft(DraftInput(day=TODAY,items=[PortionInput(food_id=f['id'],amount=1,unit='serving')]),origin='ai',raw_text='合成'*8000)
        raw,_=diet_backup.export_bytes();self.assertEqual(len(diet_backup.validate(raw)['diet_drafts'][0]['raw_text']),16000)
    def test_model_failure_does_not_write_and_provider_details_are_hidden(self):
        with patch.object(diet_ai,'configured',return_value=True),patch.object(diet_ai.llm_client,'chat',AsyncMock(side_effect=RuntimeError('private-key'))):
            with self.assertRaises(DietError) as error:asyncio.run(diet_ai.natural_draft(diet_ai.NaturalInput(text='未知合成餐',day=TODAY)))
        self.assertNotIn('private-key',str(error.exception));self.assertFalse(store.summary(TODAY)['drafts'])
    def test_model_cannot_supply_identifiers_or_nonfinite_nutrition(self):
        for item in [{'name':'未知餐','food_id':'other','amount':1,'unit':'serving','kcal':100},{'name':'未知餐','amount':-2,'kcal':100}]:
            with patch.object(diet_ai,'configured',return_value=True),patch.object(diet_ai.llm_client,'chat',AsyncMock(return_value=json.dumps({'items':[item]}))):
                with self.assertRaises(DietError):asyncio.run(diet_ai.natural_draft(diet_ai.NaturalInput(text='未知合成餐',day=TODAY)))
        self.assertFalse(store.summary(TODAY)['entries'])
    def test_future_advice_and_empty_journal_do_not_call_model(self):
        d=store.make_draft(DraftInput(day=TODAY+timedelta(days=1),items=[PortionInput(name='合成餐',unit='serving',amount=1,kcal=200)]));store.confirm(d['id'],1)
        with patch.object(diet_ai.llm_client,'chat',AsyncMock(side_effect=AssertionError)):
            self.assertFalse(asyncio.run(diet_ai.advice(TODAY))['used_ai'])
            self.assertFalse(asyncio.run(diet_ai.advice(TODAY+timedelta(days=1)))['used_ai'])
    def test_ai_advice_cannot_mutate_ledger_or_targets(self):
        self.profile();store.confirm(self.draft()['id'],1);before=store.summary(TODAY)
        raw=json.dumps({'summary':'记录中的蛋白质信息尚不完整。','suggestions':['核对常吃食物的营养标签。']})
        with patch.object(diet_ai,'configured',return_value=True),patch.object(diet_ai.llm_client,'chat',AsyncMock(return_value=raw)):
            result=asyncio.run(diet_ai.advice(TODAY))
        self.assertTrue(result['used_ai']);self.assertEqual(before,store.summary(TODAY))
    def test_advice_cautions_are_not_confused_with_extreme_recommendations(self):
        store.confirm(self.draft()['id'],1)
        for sentence,allowed in [('不将未记录餐次视为禁食。',True),('未记录餐次不代表禁食。',True),('每天进行禁食。',False),('未记录不代表禁食，但建议禁食。',False)]:
            with patch.object(diet_ai,'configured',return_value=True),patch.object(diet_ai.llm_client,'chat',AsyncMock(return_value=json.dumps({'summary':'请补全饮食记录。','suggestions':[sentence]}))):
                if allowed:self.assertTrue(asyncio.run(diet_ai.advice(TODAY))['used_ai'])
                else:
                    with self.assertRaises(DietError):asyncio.run(diet_ai.advice(TODAY))
    def test_diet_query_citation_template_is_verifiable_and_required(self):
        from backend import diet_tools, ai_quality
        from backend.tool_registry import ToolRegistry
        store.confirm(self.draft()['id'],1)
        registry=ToolRegistry();diet_tools.register(registry);task={'id':'synthetic','sources':{},'observations':[]}
        value=asyncio.run(registry.dispatch(task,'get_diet_summary',{'day':str(TODAY)}))
        task['observations'].append({'tool':'get_diet_summary','result':value})
        with self.assertRaises(ValueError):ai_quality.finish_check(task,[],[],value['summary_sentence'])
        checked=ai_quality.finish_check(task,[value['source_id']],[value['citation_template']],value['summary_sentence'])
        self.assertEqual(checked['verified_quotes'],1)


from backend.tests import test_accounts as fixtures
class DietApiTests(unittest.TestCase):
    setUp=fixtures.AccountTests.setUp;tearDown=fixtures.AccountTests.tearDown;register=fixtures.AccountTests.register;login=fixtures.AccountTests.login
    def test_auth_isolation_validation_and_csrf(self):
        self.assertEqual(self.client.get('/api/diet/foods').status_code,401);self.register()
        body={'name':'合成餐','basis':'serving','kcal':321}
        f=self.client.post('/api/diet/foods',json=body).json()
        d=self.client.post('/api/diet/drafts',json={'day':str(TODAY),'items':[{'food_id':f['id'],'amount':1,'unit':'serving'}]}).json()
        self.assertEqual(self.client.get('/api/diet/day').status_code,200)
        self.assertEqual(self.client.post('/api/diet/foods',json=body,headers={'Origin':'https://evil.example'}).status_code,403)
        self.assertEqual(self.client.post('/api/diet/foods',json={**body,'kcal':-10}).status_code,422)
        self.register('Bob','bob-password')
        self.assertNotIn(f['id'],self.client.get('/api/diet/foods').text)
        self.assertEqual(self.client.post('/api/diet/drafts/'+d['id']+'/confirm',json={'expected_revision':1}).status_code,404)
        self.assertEqual(self.client.get('/api/diet/day').json()['entries'],[])
        self.login();self.assertEqual(self.client.post('/api/diet/drafts/'+d['id']+'/confirm',json={'expected_revision':1}).status_code,200)
    def test_backup_restore_and_csv(self):
        self.register();f=self.client.post('/api/diet/foods',json={'name':'=SUM(1,2)','basis':'serving','kcal':321}).json()
        d=self.client.post('/api/diet/drafts',json={'day':str(TODAY),'items':[{'food_id':f['id'],'amount':1,'unit':'serving'}]}).json()
        self.client.post('/api/diet/drafts/'+d['id']+'/confirm',json={'expected_revision':1})
        csv=self.client.get('/api/diet/export.csv');self.assertEqual(csv.status_code,200);self.assertIn("'=SUM",csv.text)
        exported=self.client.post('/api/backup/export',json={'categories':['diet'],'password':'backup-pass'})
        self.assertEqual(exported.status_code,200,exported.text[:100])
        preview=self.client.post('/api/backup/preview',files={'file':('diet.zip',exported.content)},data={'password':'backup-pass'})
        self.assertEqual(preview.status_code,200,preview.text);self.assertEqual(preview.json()['categories'][0]['key'],'diet')
        imported=self.client.post('/api/backup/import',files={'file':('diet.zip',exported.content)},data={'password':'backup-pass','categories':'["diet"]','mode':'replace'})
        self.assertEqual(imported.status_code,200,imported.text);self.assertEqual(self.client.get('/api/diet/day').json()['totals']['kcal'],321)


if __name__=='__main__':unittest.main()

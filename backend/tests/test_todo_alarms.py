"""Real isolated storage and frozen clocks; no model/network calls."""
import tempfile,unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch
from backend.todos import TodoInput,TodoPatch,TodoStore,TodoTimePoint,LOCAL_TZ
from backend.todo_alarms import AlarmStore,scheduled
from backend.todo_intelligence import fallback,urgency

NOW=datetime(2026,12,3,10,0,tzinfo=LOCAL_TZ)

class AlarmTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.todos=TodoStore(self.root/'todos.json');self.alarms=AlarmStore(self.root,self.todos)
    def tearDown(self):self.temp.cleanup()
    def create(self,**kw):return self.todos.create(TodoInput(**{'title':'考试报名','due_at':'2026-12-10T10:00',**kw}))
    def test_real_critical_domains_and_incidental_small_task(self):
        for title in ('考试报名','奖学金申请','提交毕业材料','实习面试','论文答辩'):
            with self.subTest(title=title):self.assertEqual(self.create(title=title).priority,'critical')
        self.assertEqual(fallback('买咖啡','考试前喝一杯')[0],'low')
        self.assertEqual(fallback('看考试段子')[0],'low')
    def test_manual_lock_and_bounded_preference_examples(self):
        item=self.create();changed=self.todos.update(item.id,TodoPatch(priority='low'))
        self.assertEqual(changed.priority_mode,'manual')
        with self.assertRaisesRegex(ValueError,'锁定'):
            self.todos.update(item.id,TodoPatch(priority='critical'),origin='agent')
        self.assertEqual(self.alarms.preferences()[0]['after'],'low')
        self.assertEqual(self.todos.get(item.id).priority,'low')
    def test_priority_and_learning_example_are_atomic_on_write_failure(self):
        from backend.persistence.core_store import CoreStore
        item=self.create();original=CoreStore.replace
        def fail_examples(store,collection,rows):
            if collection=='todo.priority.examples':raise OSError('synthetic disk failure')
            return original(store,collection,rows)
        with patch.object(CoreStore,'replace',fail_examples),self.assertRaises(OSError):
            self.todos.update(item.id,TodoPatch(priority='low'))
        self.assertEqual(self.todos.get(item.id).priority,'critical');self.assertEqual(self.alarms.preferences(),[])
    def test_ai_reason_is_only_labelled_ai_for_agent_call(self):
        data=TodoInput(title='确认实验安排',priority='critical',priority_mode='auto',priority_reason='后天是博士毕业的最后手续')
        item=self.todos.create(data,judgement='ai');self.assertEqual(item.priority_origin,'ai');self.assertEqual(item.priority,'critical')
        local=self.todos.create(data);self.assertEqual(local.priority_origin,'rules')
    def test_urgency_sorts_importance_before_small_task(self):
        exam=self.create(due_at='2027-01-10');small=self.create(title='取快递',due_at='2026-12-03T10:00')
        self.assertGreater(urgency(exam,NOW)['score'],urgency(small,NOW)['score'])
        self.assertEqual(urgency(small,NOW)['label'],'24小时内')
    def test_clear_times_extracted_and_ambiguous_year_not_guessed(self):
        item=self.create(notes='报名截止：2026年12月5日18：00；考试开始：2026年12月10日10:00；面试：12月8日9:00')
        self.assertEqual({p.at for p in item.time_points},{'2026-12-05T18:00','2026-12-10T10:00'})
        self.assertTrue(all(p.origin=='rules' for p in item.time_points))
    def test_invalid_key_time_is_rejected(self):
        with self.assertRaises(ValueError):TodoTimePoint(label='考试',at='2026-02-31')
    def test_same_instant_is_one_alarm_with_all_action_labels(self):
        self.create(time_points=[TodoTimePoint(label='报名截止',at='2026-12-10T10:00'),TodoTimePoint(label='缴费截止',at='2026-12-10T10:00')])
        rows=self.alarms.poll(now=NOW)['items'];self.assertEqual(len(rows),1)
        self.assertIn('报名截止',rows[0]['label']);self.assertIn('缴费截止',rows[0]['label'])
    def test_leads_and_exact_time_do_not_ring_early(self):
        item=self.create()
        self.assertEqual(list(scheduled(item,NOW.replace(hour=8,minute=59))),[])
        event=list(scheduled(item,NOW))[0];self.assertEqual(event['phase'],'提前7天')
        self.assertTrue(event['catch_up'])
    def test_ack_is_persistent_and_does_not_complete_or_cancel_future_stage(self):
        item=self.create();event=self.alarms.poll(now=NOW)['items'][0]
        self.alarms.acknowledge([event['id']],now=NOW)
        reboot=AlarmStore(self.root,TodoStore(self.root/'todos.json'))
        self.assertEqual(reboot.poll(now=NOW)['total'],0)
        self.assertEqual(self.todos.get(item.id).status,'pending')
        later=reboot.poll(now=NOW+timedelta(days=4))
        self.assertEqual(later['total'],1);self.assertEqual(later['items'][0]['phase'],'提前3天')
    def test_sound_repeat_and_multi_client_claim(self):
        self.create()
        self.assertFalse(self.alarms.poll(now=NOW)['should_ring'])
        self.assertTrue(self.alarms.poll(audible=True,now=NOW)['should_ring'])
        self.assertFalse(self.alarms.poll(audible=True,now=NOW+timedelta(seconds=299))['should_ring'])
        self.assertTrue(self.alarms.poll(audible=True,now=NOW+timedelta(seconds=300))['should_ring'])
    def test_concurrent_clients_only_one_sound_lease(self):
        self.create()
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:AlarmStore(self.root,self.todos).poll(audible=True,now=NOW),range(4)))
        self.assertEqual(sum(r['should_ring'] for r in results),1)
    def test_catch_up_coalesces_old_stages(self):
        self.create(due_at='2026-12-03T09:00')
        result=self.alarms.poll(now=NOW)
        self.assertEqual(result['total'],1);self.assertEqual(result['items'][0]['phase'],'到点提醒')
    def test_changed_time_rejects_stale_ack(self):
        item=self.create();old=self.alarms.poll(now=NOW)['items'][0]
        self.todos.update(item.id,TodoPatch(due_at='2026-12-20T10:00'))
        with self.assertRaises(ValueError):self.alarms.acknowledge([old['id']],now=NOW)
        self.assertEqual(self.alarms.poll(now=NOW)['total'],0)
    def test_complete_delete_disable_cancel_alarms(self):
        for action in ('complete','delete','disable'):
            with self.subTest(action=action):
                item=self.create()
                if action=='disable':self.todos.update(item.id,TodoPatch(alarm_enabled=False))
                else:getattr(self.todos,action)(item.id)
                self.assertEqual(self.alarms.poll(now=NOW)['total'],0)
    def test_date_only_is_not_fabricated_deadline(self):
        self.create(due_at='2026-12-03')
        row=self.alarms.poll(now=NOW)['items'][0]
        self.assertTrue(row['date_only']);self.assertIn('默认09:00',row['phase']);self.assertEqual(row['at'],'2026-12-03')
    def test_daily_agenda_includes_key_times_even_without_primary_deadline(self):
        from backend.daily_reminders import agenda
        item=self.create(due_at=None,time_points=[TodoTimePoint(label='报名截止',at='2026-12-03T18:00'),TodoTimePoint(label='考试开始',at='2026-12-04T09:00')])
        data=agenda([item],NOW.date())
        self.assertEqual(data['due_today'][0]['time_label'],'报名截止')
        self.assertEqual(data['due_tomorrow'][0]['time_label'],'考试开始')
        self.assertEqual(data['undated'],[])
    def test_daily_repeat_key_times_do_not_invent_31_overdue_occurrences(self):
        from backend.daily_reminders import agenda
        item=self.create(due_at='2026-11-01T10:00',repeat='daily',time_points=[TodoTimePoint(label='准备',at='2026-11-01T09:00')])
        data=agenda([item],NOW.date())
        self.assertEqual(len(data['overdue']),1)
        self.assertEqual(len(data['due_today']),2);self.assertEqual(len(data['due_tomorrow']),2)
    def test_early_morning_event_never_gets_day_reminder_after_event(self):
        item=self.create(due_at='2026-12-03T08:00')
        row=list(scheduled(item,NOW))[0]
        self.assertEqual(row['scheduled_at'],'2026-12-03T08:00:00+08:00')
    def test_multiple_points_and_repeat_shift(self):
        item=self.create(repeat='monthly',time_points=[TodoTimePoint(label='准备材料',at='2026-12-08T12:00')])
        self.assertGreater(self.alarms.poll(now=NOW)['total'],1)
        with patch('backend.todos.local_now',return_value=NOW):_,following=self.todos.complete(item.id)
        self.assertEqual(following.time_points[0].at,'2027-01-08T12:00')
    def test_snooze_only_for_noncritical(self):
        item=self.create(priority='low',priority_mode='manual',due_at='2026-12-03T09:00')
        row=self.alarms.poll(now=NOW)['items'][0]
        self.alarms.snooze([row['id']],now=NOW)
        self.assertEqual(self.alarms.poll(now=NOW)['total'],0)
        self.assertEqual(self.alarms.poll(now=NOW+timedelta(minutes=10))['total'],1)
        self.todos.update(item.id,TodoPatch(priority='critical',priority_mode='manual'))
        row=self.alarms.poll(now=NOW)['items'][0]
        with self.assertRaises(ValueError):self.alarms.snooze([row['id']],now=NOW)
    def test_other_account_cannot_ack(self):
        self.create();row=self.alarms.poll(now=NOW)['items'][0]
        other=TodoStore(self.root/'other'/'todos.json');alarms=AlarmStore(self.root/'other',other)
        self.assertEqual(alarms.poll(now=NOW)['total'],0)
        with self.assertRaises(ValueError):alarms.acknowledge([row['id']],now=NOW)
    def test_repeated_note_dates_shift_once_instead_of_reintroducing_old_dates(self):
        item=self.create(notes='材料提交：2026年12月8日12:00',repeat='monthly')
        with patch('backend.todos.local_now',return_value=NOW):_,following=self.todos.complete(item.id)
        self.assertEqual([(p.at,p.origin) for p in following.time_points],[('2027-01-08T12:00','repeat')])
        self.assertEqual(self.todos.get(following.id).time_points[0].at,'2027-01-08T12:00')
    def test_repair_draft_retains_all_alarm_metadata_without_truncation(self):
        from backend.tool_validation import editable_todo_arguments
        point={'label':'报名截止','at':'wrong-but-editable','evidence':'原始依据'*200}
        draft=editable_todo_arguments('create_todo',{'title':'考试','priority':'bad','time_points':[point],'priority_mode':'auto','alarm_enabled':True,'priority_reason':'原理由'})
        self.assertEqual(draft['time_points'],[point]);self.assertEqual(draft['priority_reason'],'原理由')
    def test_acceptance_checks_normalized_metadata_and_actual_key_times(self):
        from backend import task_acceptance
        value=TodoInput(title='考试报名',time_points=[TodoTimePoint(label='报名截止',at='2026-12-10T10:00')])
        item=self.todos.create(value,judgement='ai')
        task={'input':{'text':'创建一项待办','attachments':[]},'messages':[]}
        task_acceptance.capture(task,'create_todo',value.model_dump(),{'todo_id':item.id})
        with patch('backend.todos.todo_store',self.todos):
            self.assertEqual(task_acceptance.evaluate(task)['status'],'passed')
            self.todos.update(item.id,TodoPatch(time_points=[TodoTimePoint(label='报名截止',at='2026-12-20T10:00')]))
            self.assertEqual(task_acceptance.evaluate(task)['status'],'needs_attention')
    def test_legacy_migration_is_saved_and_explicit_priority_preserved(self):
        item=self.create();row=item.model_dump()
        for key in ('intelligence_version','priority_mode','priority_origin','priority_reason','time_points','alarm_enabled'):row.pop(key,None)
        row['priority']='high';self.todos.database.replace('todos',[row])
        old=self.todos.get(item.id);self.assertEqual(old.priority,'high');self.assertEqual(old.priority_mode,'manual')
        self.assertEqual(self.todos.database.read('todos')[0]['intelligence_version'],2)

    def test_creation_id_stays_compatible_with_pre_alarm_schema(self):
        import hashlib,json
        from backend.conversation_agent import todo_creation_key
        data=TodoInput(title='整理材料',due_at='2026-12-10')
        old={'title':data.title,'notes':'','due_at':data.due_at,'priority':'normal','repeat':'none','attachments':[]}
        digest=hashlib.sha256(json.dumps(old,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        self.assertEqual(todo_creation_key({'id':'old-task'},data),'conversation-agent:old-task:todo:'+digest)

    def test_api_auth_validation_stale_ack_and_actual_persistence(self):
        from fastapi.testclient import TestClient
        from backend.main import app
        from backend.api import todos as api
        from backend import desktop
        self.create()
        with TestClient(app) as client,patch.object(api,'todo_alarms',self.alarms),patch.object(api,'todo_store',self.todos),patch.object(desktop,'controller',None),patch('backend.todo_alarms.local_now',return_value=NOW),patch.object(app.state,'allow_legacy_test_access',False):
            self.assertEqual(client.post('/api/todos/alarms/poll',json={}).status_code,401)
            with patch.object(app.state,'allow_legacy_test_access',True):
                response=client.post('/api/todos/alarms/poll',json={'audible':False});self.assertEqual(response.status_code,200)
                identity=response.json()['items'][0]['id']
                self.assertEqual(client.post('/api/todos/alarms/acknowledge',json={'event_ids':['bad']}).status_code,422)
                self.assertEqual(client.post('/api/todos/alarms/acknowledge',json={'event_ids':['0'*64]}).status_code,409)
                self.assertEqual(client.post('/api/todos/alarms/acknowledge',json={'event_ids':[identity]}).status_code,200)
                self.assertEqual(client.post('/api/todos/alarms/poll',json={}).json()['total'],0)

    def test_native_host_restores_window_and_blocks_hide_until_acknowledged(self):
        from backend.tests.test_desktop import DesktopTests
        from types import SimpleNamespace
        from unittest.mock import Mock
        host=DesktopTests().host();host.window.native=SimpleNamespace(MinimizeBox=True,InvokeRequired=False)
        store=Mock();store.poll.return_value={'items':[{'id':'event'}],'critical_pending':True,'should_ring':False}
        with patch('backend.accounts.remembered',return_value=({'id':'synthetic-alarm-owner'},None)),patch('backend.todo_alarms.todo_alarms',store):
            host.refresh_alarm_reminders();self.assertTrue(host.alarm_pending);self.assertFalse(host.window.native.MinimizeBox)
            self.assertFalse(host.on_close());host.window.hide.assert_not_called();self.assertFalse(host.prepare_exit()['ok'])
            store.poll.return_value={'items':[],'critical_pending':False,'should_ring':False}
            host.refresh_alarm_reminders();self.assertTrue(host.window.native.MinimizeBox);self.assertFalse(host.alarm_pending)
            host.on_close();host.window.hide.assert_called_once()

    def test_native_background_watch_checks_alarm_with_window_hidden(self):
        from backend.tests.test_desktop import DesktopTests
        from unittest.mock import Mock
        host=DesktopTests().host();host.refresh_daily_reminders=Mock();host.refresh_alarm_reminders=Mock()
        host.stopped=Mock();host.stopped.is_set.side_effect=[False,True]
        host.watch_daily_reminders();host.refresh_alarm_reminders.assert_called_once();host.stopped.wait.assert_called_once_with(10)
    def test_alarm_read_error_does_not_forge_an_unread_daily_agenda(self):
        from backend.tests.test_desktop import DesktopTests
        from unittest.mock import Mock
        host=DesktopTests().host();host.refresh_daily_reminders=Mock();host.refresh_alarm_reminders=Mock(side_effect=OSError('synthetic alarm read error'))
        host.stopped=Mock();host.stopped.is_set.side_effect=[False,True]
        with self.assertLogs(level='ERROR'):host.watch_daily_reminders()
        self.assertFalse(host.reminder_pending)

    def test_repeat_ack_never_reveals_older_unacknowledged_occurrences(self):
        self.create(title='每日记录',priority='low',priority_mode='manual',repeat='daily',due_at='2026-11-01T09:00')
        rows=self.alarms.poll(now=NOW)['items']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['at'],'2026-12-03T09:00')
        self.assertGreater(rows[0]['older_occurrences_coalesced'],0)
        self.alarms.acknowledge([rows[0]['id']],now=NOW)
        self.assertEqual(AlarmStore(self.root,self.todos).poll(now=NOW)['total'],0)
        tomorrow=NOW+timedelta(days=1)
        self.assertEqual(self.alarms.poll(now=tomorrow)['items'][0]['at'],'2026-12-04T09:00')

    def test_dates_support_spaces_and_convert_utc(self):
        item=self.create(due_at=None,notes='报名截止：2026 年 12 月 8 日 10:00；考试开始：2026-12-09T01:00Z')
        self.assertEqual({p.at for p in item.time_points},{'2026-12-08T10:00','2026-12-09T09:00'})

    def test_conflicting_or_rescheduled_notes_require_confirmation(self):
        for notes in ('报名截止：2026-12-08 10:00；报名截止：2026-12-09 10:00',
                      '报名截止原定2026-12-08 10:00，改为2026-12-09 10:00，尚未确认'):
            with self.subTest(notes=notes):
                item=self.create(due_at=None,notes=notes)
                self.assertEqual(item.time_points,[])
                self.assertTrue(item.time_warnings)

    def test_explicit_current_time_supersedes_note_inference(self):
        item=self.create(due_at=None,notes='报名截止：2026-12-08 10:00',time_points=[TodoTimePoint(label='报名截止',at='2026-12-09T10:00')])
        self.assertEqual([p.at for p in item.time_points],['2026-12-09T10:00'])

    def test_version_one_auto_priority_migration_does_not_lock(self):
        item=self.create();row=item.model_dump();row['intelligence_version']=1
        self.todos.database.replace('todos',[row])
        upgraded=self.todos.get(item.id)
        self.assertEqual(upgraded.priority_mode,'auto')
        self.assertEqual(upgraded.intelligence_version,2)

    def test_priority_causal_relation_and_background_are_distinct(self):
        for title,notes,expected in (
            ('提交论文后聚餐','','critical'),
            ('复习期末后打游戏','','critical'),
            ('看电影《毕业》','','low'),
            ('整理去年的奖学金存档','','normal'),
            ('补齐材料','用于毕业审核，缺失不能毕业','critical'),
            ('整理材料','听说今年有奖学金，和本事项无关','normal'),
            ('整理材料','闲聊期末和考研新闻，与本事项无关','normal'),
            ('缴纳房租','','high')):
            with self.subTest(title=title,notes=notes):self.assertEqual(fallback(title,notes)[0],expected)

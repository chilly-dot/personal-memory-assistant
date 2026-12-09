"""Daily agenda, durable acknowledgement, API and native lifecycle regressions."""
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from backend import desktop
from backend.daily_reminders import DailyReminderStore, ReminderConflict, agenda
from backend.todos import LOCAL_TZ, TodoInput, TodoPatch, TodoStore
from backend.runtime_paths import account_scope
from backend.tests import test_desktop as desktop_tests


NOW=datetime(2026,10,27,9,0,tzinfo=LOCAL_TZ)


class DailyReminderTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.todos=TodoStore(self.root/'todos.json')
        self.reminders=DailyReminderStore(self.root/'daily-reminder.json',self.todos)
        self.clock=patch('backend.daily_reminders.local_now',return_value=NOW);self.clock.start()

    def tearDown(self):
        self.clock.stop();self.temp.cleanup()

    def todo(self,title,**kwargs):return self.todos.create(TodoInput(title=title,**kwargs))

    def test_groups_include_undated_exclude_completed_and_later(self):
        for title,due in [('today','2026-10-27T08:00'),('tomorrow','2026-10-28T15:00'),('overdue','2026-10-26'),('undated',None),('future','2026-10-29')]:self.todo(title,due_at=due)
        done=self.todo('completed',due_at='2026-10-27');self.todos.complete(done.id)
        data=self.reminders.snapshot()
        for key,title in [('due_today','today'),('due_tomorrow','tomorrow'),('overdue','overdue'),('undated','undated')]:
            self.assertEqual([r['title'] for r in data[key]],[title])
        self.assertEqual(data['date'],'2026-10-27');self.assertEqual(data['total'],4)
        self.assertTrue(data['required']);self.assertFalse(self.reminders.path.exists())

    def test_empty_agenda_still_requires_explicit_confirmation(self):
        data=self.reminders.snapshot();self.assertEqual(data['total'],0);self.assertTrue(data['required'])
        self.assertFalse(self.reminders.snapshot()['acknowledged'])
        self.assertTrue(self.reminders.acknowledge(data['date'],data['review_id'])['acknowledged'])

    def test_ack_survives_restart_and_does_not_complete_todos(self):
        item=self.todo('do this',due_at='2026-10-27')
        data=self.reminders.snapshot();self.reminders.acknowledge(data['date'],data['review_id'])
        restarted=DailyReminderStore(self.reminders.path,self.todos)
        self.assertFalse(restarted.snapshot()['required']);self.assertEqual(self.todos.get(item.id).status,'pending')

    def test_same_day_changed_count_or_new_tasks_do_not_repeat(self):
        data=self.reminders.snapshot();self.reminders.acknowledge(data['date'],data['review_id'])
        self.todo('new task');self.assertFalse(self.reminders.snapshot()['required'])

    def test_next_day_and_stale_review_cannot_be_acknowledged(self):
        data=self.reminders.snapshot();self.reminders.acknowledge(data['date'],data['review_id'])
        with patch('backend.daily_reminders.local_now',return_value=NOW.replace(day=28)):
            self.assertTrue(self.reminders.snapshot()['required'])
            with self.assertRaises(ReminderConflict):self.reminders.acknowledge(data['date'],data['review_id'])

    def test_edit_between_read_and_confirm_requires_review_again(self):
        item=self.todo('original');data=self.reminders.snapshot()
        self.todos.update(item.id,TodoPatch(title='changed'))
        with self.assertRaises(ReminderConflict):self.reminders.acknowledge(data['date'],data['review_id'])
        self.assertTrue(self.reminders.snapshot()['required']);self.assertFalse(self.reminders.path.exists())

    def test_write_error_keeps_confirmation_required(self):
        data=self.reminders.snapshot()
        with patch('backend.daily_reminders.os.replace',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):self.reminders.acknowledge(data['date'],data['review_id'])
        self.assertTrue(self.reminders.snapshot()['required'])

    def test_repeated_daily_weekly_monthly_occurrences_without_writing(self):
        self.todo('daily',due_at='2026-10-20T08:30',repeat='daily')
        self.todo('weekly',due_at='2026-10-21',repeat='weekly')
        self.todo('monthly',due_at='2026-09-27',repeat='monthly')
        before=self.todos.database.path.read_bytes();data=self.reminders.snapshot()
        self.assertEqual({r['title'] for r in data['due_today']},{'daily','monthly'})
        self.assertEqual({r['title'] for r in data['due_tomorrow']},{'daily','weekly'})
        self.assertEqual(data['due_today'][0]['due_at'][:10],'2026-10-27')
        self.assertEqual(self.todos.database.path.read_bytes(),before)

    def test_month_end_anchor_and_leap_day(self):
        self.todo('month end',due_at='2024-01-31T18:00',repeat='monthly')
        data=self.reminders.snapshot(date(2024,2,28))
        self.assertEqual(data['due_today'],[])
        self.assertEqual(data['due_tomorrow'][0]['due_at'],'2024-02-29T18:00')

    def test_future_repeat_does_not_project_before_start(self):
        self.todo('future',due_at='2026-11-27',repeat='daily')
        self.assertEqual(self.reminders.snapshot()['total'],0)

    def test_accounts_have_independent_confirmation_and_review_tokens(self):
        with patch('backend.runtime_paths.ROOT_DATA_DIR',self.root):
            with account_scope('a'):
                first=DailyReminderStore(store=self.todos);a=first.snapshot();first.acknowledge(a['date'],a['review_id'])
            with account_scope('b'):
                second=DailyReminderStore(store=self.todos);b=second.snapshot()
                self.assertTrue(b['required']);self.assertNotEqual(a['review_id'],b['review_id'])
                self.assertNotEqual(first.path,second.path)

    def test_api_unauthenticated_is_rejected_and_stale_payload_is_409(self):
        from backend.main import app
        from backend.api import todos as api
        with TestClient(app) as client,patch.object(api,'daily_reminders',self.reminders),patch.object(desktop,'controller',None),patch.object(app.state,'allow_legacy_test_access',False):
            self.assertEqual(client.get('/api/todos/reminders').status_code,401)
            self.assertEqual(client.post('/api/todos/reminders/acknowledge',json={'day':'2026-10-27','review_id':'a'*64}).status_code,401)
            with patch.object(app.state,'allow_legacy_test_access',True):
                data=client.get('/api/todos/reminders').json()
                self.todo('edit after reading')
                body={'day':data['date'],'review_id':data['review_id']}
                self.assertEqual(client.post('/api/todos/reminders/acknowledge',json=body).status_code,409)
                data=client.get('/api/todos/reminders').json();body['review_id']=data['review_id']
                self.assertEqual(client.post('/api/todos/reminders/acknowledge',json=body).status_code,200)
                self.assertFalse(client.get('/api/todos/reminders').json()['required'])


class ReminderDesktopTests(unittest.TestCase):
    def test_pending_blocks_close_minimize_and_installer_without_destroy(self):
        host=desktop_tests.DesktopTests().host();host.reminder_pending=True
        self.assertFalse(host.on_close());host.window.hide.assert_not_called()
        host.on_minimized();host.window.restore.assert_called_once()
        self.assertFalse(host.prepare_exit()['ok']);host.window.destroy.assert_not_called()

    def test_confirmation_restores_normal_close_to_tray(self):
        host=desktop_tests.DesktopTests().host();host.set_reminder_pending(True);host.set_reminder_pending(False)
        host.on_close();host.window.hide.assert_called_once()

    def test_autostart_pending_shows_existing_single_window(self):
        host=desktop_tests.DesktopTests().host();host.webview.settings={};host.webview.create_window.return_value=MagicMock()
        with patch.object(host,'reminder_required',return_value=True):host.create_window(hidden=True)
        self.assertFalse(host.webview.create_window.call_args.kwargs['hidden'])
        self.assertTrue(host.reminder_pending)

    def test_confirmed_autostart_remains_in_tray(self):
        host=desktop_tests.DesktopTests().host();host.webview.settings={};host.webview.create_window.return_value=MagicMock()
        with patch.object(host,'reminder_required',return_value=False):host.create_window(hidden=True)
        self.assertTrue(host.webview.create_window.call_args.kwargs['hidden'])

    def test_shutdown_still_allowed_and_unconfirmed_day_not_acknowledged(self):
        from types import SimpleNamespace
        host=desktop_tests.DesktopTests().host();host.reminder_pending=True
        args=SimpleNamespace(CloseReason='WindowsShutDown',Cancel=True)
        host.on_native_close(None,args);self.assertFalse(args.Cancel);self.assertTrue(host.on_close())

    def test_startup_enabled_once_and_later_opt_out_is_respected(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(desktop.sys,'platform','win32'),patch.object(desktop.sys,'frozen',True,create=True),patch.object(desktop,'set_startup') as enable:
            desktop.initialize_daily_startup(Path(tmp));desktop.initialize_daily_startup(Path(tmp))
            enable.assert_called_once_with(True)


if __name__=='__main__':unittest.main()

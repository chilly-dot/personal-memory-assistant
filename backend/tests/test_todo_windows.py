"""Existing range todos must be visible throughout their actionable window."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from backend.daily_reminders import DailyReminderStore, agenda
from backend.todo_windows import todo_window
from backend.todos import TodoInput, TodoItem, TodoStore


class TodoWindowTests(unittest.TestCase):
    def item(self, **kw):
        return TodoItem(title='视频学习', due_at='2026-12-13T23:59',
                        notes='视频学习时间：2026年10月12日 00:00 — 2026年12月13日 23:59:59\n注意：期末考试时间为2026年12月14日8:00－12月17日23:00。', **kw)

    def test_screenshot_learning_is_active_on_november_third(self):
        item=self.item()
        self.assertEqual(todo_window(item), ('2026-10-12T00:00','2026-12-13T23:59'))
        data=agenda([item],date(2026,11,3))
        self.assertEqual([r['id'] for r in data['due_today']],[item.id])
        self.assertEqual(data['due_today'][0]['reminder_reason'],'进行中')
        self.assertFalse(data['due_tomorrow']);self.assertFalse(data['overdue'])

    def test_exam_does_not_remind_before_its_window(self):
        exam=TodoItem(title='期末考试（12.14 8:00-12.17 23:00窗口内）',due_at='2026-12-17T23:00',notes='期末考试时间：2026年12月14日8:00 — 2026年12月17日23:00\n前置条件：视频学习在12月13日前完成。')
        self.assertEqual(agenda([exam],date(2026,11,3))['total'],0)
        self.assertEqual(agenda([exam],date(2026,12,13))['due_tomorrow'][0]['reminder_reason'],'明日开始')
        self.assertEqual(agenda([exam],date(2026,12,15))['due_today'][0]['reminder_reason'],'进行中')

    def test_start_end_and_overdue_boundaries(self):
        item=self.item()
        for day,reason in [(date(2026,10,12),'今日开始'),(date(2026,12,13),'今日截止')]:
            self.assertEqual(agenda([item],day)['due_today'][0]['reminder_reason'],reason)
        self.assertFalse(agenda([item],date(2026,10,10))['due_today'])
        self.assertEqual(agenda([item],date(2026,12,12))['due_tomorrow'][0]['reminder_reason'],'明日截止')
        after=agenda([item],date(2026,12,14))
        self.assertEqual(len(after['overdue']),1);self.assertFalse(after['due_today'])

    def test_completed_range_is_excluded(self):
        self.assertEqual(agenda([self.item(status='completed')],date(2026,11,3))['total'],0)

    def test_formats_cross_year_and_leap_year(self):
        for text in ['2026-10-12 00:00 — 2026-12-13 23:59:59','2026/10/12 至 2026/12/13','10.12-12.13','2026年10月12日到12月13日','2026-10-12T00:00~2026-12-13T23:59','2026 年 10 月 12 日 00：00－2026 年 12 月 13 日 23：59']:
            with self.subTest(text=text):
                item=TodoItem(title='学习',notes=text,due_at='2026-12-13T23:59')
                self.assertEqual(todo_window(item)[0],'2026-10-12T00:00')
        item=TodoItem(title='12.28—1.5',due_at='2027-01-05')
        self.assertEqual(todo_window(item)[0],'2026-12-28T00:00')
        leap=TodoItem(title='2024-02-29至2024-03-02',due_at='2024-03-02')
        self.assertEqual(len(agenda([leap],date(2024,2,29))['due_today']),1)

    def test_unrelated_ranges_never_advance_deadline(self):
        item=TodoItem(title='视频学习截止',notes='考试时间：2026年12月14日8:00—12月17日23:00',due_at='2026-12-13T23:59')
        self.assertIsNone(todo_window(item))
        self.assertEqual(agenda([item],date(2026,11,3))['total'],0)

    def test_invalid_ambiguous_or_mismatched_times_are_not_guessed(self):
        for text in ['2026-02-30至2026-12-13','2026-12-14至2026-12-13','10.12—12.13；11.01—12.13','2026-10-12T00:00—2026-12-13T08:00']:
            with self.subTest(text=text):
                self.assertIsNone(todo_window(TodoItem(title='学习',notes=text,due_at='2026-12-13T23:59')))

    def test_full_notes_take_precedence_over_short_title(self):
        item=TodoItem(title='10.12-12.13截止',notes='2026年10月12日8:00—2026年12月13日23:59',due_at='2026-12-13T23:59')
        self.assertEqual(todo_window(item)[0],'2026-10-12T08:00')

    def test_repeat_and_undated_keep_previous_semantics(self):
        for item in [self.item(repeat='daily'),TodoItem(title='10.12-12.13')]:
            self.assertIsNone(todo_window(item))

    def test_legacy_read_is_read_only_and_review_changes_with_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=TodoStore(Path(tmp)/'todos.json')
            item=self.item();store.create(TodoInput(**item.model_dump()))
            before=store.database.path.read_bytes()
            reminder=DailyReminderStore(Path(tmp)/'daily.json',store)
            data=reminder.snapshot(date(2026,11,3))
            self.assertEqual(data['total'],1);self.assertTrue(data['required'])
            self.assertEqual(store.database.path.read_bytes(),before)
            from backend.todos import TodoPatch
            saved=store.list()[0];store.update(saved.id,TodoPatch(notes='取消了该办理时间范围'))
            self.assertNotEqual(data['review_id'],reminder.snapshot(date(2026,11,3))['review_id'])

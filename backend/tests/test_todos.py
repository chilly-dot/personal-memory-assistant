"""待办状态与对话查询的隔离测试，不触碰 backend/data。"""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import todo_chat
from backend.todos import LOCAL_TZ, TodoInput, TodoPatch, TodoStore, is_overdue, next_due


class TodoStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = TodoStore(Path(self.temp.name) / "todos.json")

    def tearDown(self):
        self.temp.cleanup()

    def test_crud_status_sort_and_history(self):
        later = self.store.create(TodoInput(title="提交报告", due_at="2026-10-12", priority="high"))
        earlier = self.store.create(TodoInput(title="发送邮件", due_at="2026-10-05"))
        self.assertEqual([it.id for it in self.store.list()], [later.id, earlier.id])
        changed = self.store.update(later.id, TodoPatch(title="提交最终报告"))
        self.assertEqual(changed.title, "提交最终报告")
        completed, following = self.store.complete(earlier.id)
        self.assertEqual(completed.status, "completed")
        self.assertIsNone(following)
        self.assertEqual([it.id for it in self.store.list()], [later.id])
        self.assertEqual([it.id for it in self.store.list("completed")], [earlier.id])
        self.assertTrue(self.store.delete(earlier.id))
        self.assertFalse(self.store.delete(earlier.id))

    def test_repeat_generates_next_once_and_preserves_month_day(self):
        today = date.today()
        jan = next_due("2026-01-31", "monthly", today=date(2026, 1, 31), anchor_day=31)
        self.assertEqual(jan, "2026-02-28")
        mar = next_due(jan, "monthly", today=date(2026, 2, 28), anchor_day=31)
        self.assertEqual(mar, "2026-03-31")
        first = self.store.create(TodoInput(title="每周复盘", due_at=today.isoformat(), repeat="weekly"))
        done, following = self.store.complete(first.id)
        self.assertEqual(done.status, "completed")
        self.assertEqual(following.status, "pending")
        self.assertEqual(following.series_id, first.id)
        self.assertEqual(self.store.complete(first.id)[1].id, following.id)
        self.assertEqual(len(self.store.list("all")), 2)

    def test_due_and_repeat_validation(self):
        with self.assertRaises(ValueError):
            TodoInput(title="  ")
        with self.assertRaises(ValueError):
            TodoInput(title="无日期重复", repeat="daily")
        with self.assertRaises(ValueError):
            TodoInput(title="错误日期", due_at="2026-02-31")
        item = self.store.create(TodoInput(title="今天下午", due_at="2026-10-03T16:00"))
        self.assertTrue(is_overdue(item, datetime(2026, 10, 3, 16, 1, tzinfo=LOCAL_TZ)))
        self.assertFalse(is_overdue(item, datetime(2026, 10, 3, 15, 59, tzinfo=LOCAL_TZ)))

    def test_query_uses_current_pending_state(self):
        first = self.store.create(TodoInput(title="整理档案", due_at="2026-10-15"))
        second = self.store.create(TodoInput(title="提交材料", due_at="2026-10-12"))
        self.store.complete(first.id)
        with patch.object(todo_chat, "todo_store", self.store):
            self.assertEqual(todo_chat.todo_query_kind("我还有哪些没完成的事？"), "pending")
            self.assertEqual(todo_chat.todo_query_kind("我最近还有啥要办的吗？"), "pending")
            self.assertEqual(todo_chat.todo_query_kind("今天要做什么？"), "today")
            self.assertEqual(todo_chat.todo_query_kind("有哪些已逾期？"), "overdue")
            answer = todo_chat.todo_query_answer("pending")
            self.assertIn(second.title, answer)
            self.assertNotIn(first.title, answer)

    def test_chat_capture_creates_one_item(self):
        async def fake_chat(*_args, **_kwargs):
            return '{"create":true,"title":"提交报告","notes":"","due_at":"2026-10-12","priority":"normal","repeat":"none"}'
        with patch.object(todo_chat, "todo_store", self.store), patch.object(todo_chat.llm_client, "chat", AsyncMock(side_effect=fake_chat)):
            item, failed = asyncio.run(todo_chat.maybe_capture_todo("记住下周提交报告", "working-1"))
            self.assertFalse(failed)
            self.assertEqual(item.title, "提交报告")
            again, _ = asyncio.run(todo_chat.maybe_capture_todo("记住下周提交报告", "working-1"))
            self.assertEqual(again.id, item.id)
            self.assertEqual(len(self.store.list()), 1)


if __name__ == "__main__":
    unittest.main()

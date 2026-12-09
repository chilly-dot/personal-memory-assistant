"""文件聊天意图的隔离测试：只 mock 模型，不读写用户数据。"""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from backend import file_chat
from backend.todos import TodoItem


class FileChatIntentTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_todo_returns_validated_input_without_files(self):
        response = '{"action":"create_todo","todo":{"title":"提交报告","notes":"","due_at":"2026-10-12","priority":"high","repeat":"none"}}'
        with patch.object(file_chat.llm_client, "chat", AsyncMock(return_value=response)):
            result = await file_chat.classify_file_chat("记住 10 月 12 日提交报告，附件是材料", ["材料.pdf"], [])
        self.assertEqual(result.action, "create_todo")
        self.assertEqual(result.todo.title, "提交报告")
        self.assertEqual(result.todo.due_at, "2026-10-12")
        self.assertFalse(result.error)
        self.assertEqual(getattr(result.todo, "attachments", []), [])

    async def test_existing_target_must_be_pending_candidate_id(self):
        pending = TodoItem(title="提交报告")
        completed = TodoItem(title="旧报告", status="completed")
        for target in ("made-up-id", completed.id):
            response = '{"action":"attach_existing_todo","todo_id":"' + target + '"}'
            with patch.object(file_chat.llm_client, "chat", AsyncMock(return_value=response)):
                result = await file_chat.classify_file_chat("把文件附到旧报告", ["材料.zip"], [pending, completed])
            self.assertEqual(result.action, "none")
            self.assertTrue(result.error)
        response = '{"action":"attach_existing_todo","todo_id":"' + pending.id + '"}'
        with patch.object(file_chat.llm_client, "chat", AsyncMock(return_value=response)):
            result = await file_chat.classify_file_chat("把文件附到提交报告", ["材料.zip"], [pending])
        self.assertEqual(result.todo_id, pending.id)

    async def test_memory_fields_and_invalid_output(self):
        response = '{"action":"create_memory","memory":{"category":"honor","title":"获奖证书","text":"用户说明这是一张获奖证书，原件已存档。"}}'
        with patch.object(file_chat.llm_client, "chat", AsyncMock(return_value=response)):
            result = await file_chat.classify_file_chat("把这张获奖证书存入记忆", ["证书.pdf"], [])
        self.assertEqual((result.action, result.category), ("create_memory", "honor"))
        self.assertFalse(result.error)
        with patch.object(file_chat.llm_client, "chat", AsyncMock(return_value="not json")):
            failed = await file_chat.classify_file_chat("把文件存为记忆", ["证书.pdf"], [])
        self.assertEqual(failed.action, "none")
        self.assertTrue(failed.error)

    async def test_file_only_is_unresolved_without_model_call(self):
        fake = AsyncMock()
        with patch.object(file_chat.llm_client, "chat", fake):
            result = await file_chat.classify_file_chat("", ["档案.docx"], [])
        self.assertEqual(result.action, "none")
        self.assertTrue(result.error)
        fake.assert_not_awaited()

    async def test_ten_files_allowed_and_eleventh_rejected(self):
        filenames = [f"材料-{index}.pdf" for index in range(10)]
        response = '{"action":"create_memory","memory":{"category":"other","title":"资料","text":"我的资料原件已存档"}}'
        fake = AsyncMock(return_value=response)
        with patch.object(file_chat.llm_client, "chat", fake):
            accepted = await file_chat.classify_file_chat("把这些资料存入记忆库", filenames, [])
            rejected = await file_chat.classify_file_chat("把这些资料存入记忆库", filenames + ["多余.pdf"], [])
        self.assertEqual(accepted.action, "create_memory")
        self.assertEqual(rejected.action, "none")
        self.assertTrue(rejected.error)
        fake.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()

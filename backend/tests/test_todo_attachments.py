"""待办、聊天与记忆块的附件契约测试；所有实体文件和待办都在临时目录。"""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException, UploadFile
from pydantic import ValidationError

from backend import todo_memory
from backend.api import attachments as attachment_api
from backend.api import chat as chat_api
from backend.api import importer as importer_api
from backend.api import memory as memory_api
from backend.api import todos as todo_api
from backend.file_chat import FileChatIntent
from backend.memory.schema import Attachment, MemoryItem
from backend.todos import TodoInput, TodoPatch, TodoStore


class FakeSemanticMemory:
    """仅在内存中模拟记忆库，防止测试调用真实 JSONL/向量写入。"""

    def __init__(self):
        self.items: list[MemoryItem] = []

    async def list_all(self,include_archived=False):
        return list(self.items)

    def resolve_id(self, item_id):
        return item_id

    async def write(self, item: MemoryItem):
        self.items.append(item)
        return item

    async def update(self, item_id: str, values: dict):
        item = next((it for it in self.items if it.id == item_id), None)
        if item:
            for key, value in values.items():
                setattr(item, key, value)
        return item

    async def delete(self, item_id: str):
        before = len(self.items)
        self.items = [it for it in self.items if it.id != item_id]
        return len(self.items) != before


class FakeWorkingMemory:
    def __init__(self):
        self.items: list[MemoryItem] = []

    async def write(self, item: MemoryItem):
        self.items.append(item)
        return item


class FakeSummarizer:
    def __init__(self):
        self.skips = 0

    def skip_current(self):
        self.skips += 1

    async def maybe_run(self):
        return None


class TodoAttachmentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp.name)
        self.attachment_dir = self.data_dir / "attachments"
        self.store = TodoStore(self.data_dir / "todos.json")
        self.semantic = FakeSemanticMemory()
        self.working = FakeWorkingMemory()
        self.summarizer = FakeSummarizer()
        self.patches = [
            patch('backend.runtime_paths.ROOT_DATA_DIR',self.data_dir),
            patch.object(attachment_api, "DATA_DIR", self.data_dir),
            patch.object(attachment_api, "ATTACH_DIR", self.attachment_dir),
            patch.object(todo_memory, "todo_store", self.store),
            patch.object(todo_memory, "semantic_memory", self.semantic),
            patch.object(chat_api, "todo_store", self.store),
            patch.object(chat_api, "semantic_memory", self.semantic),
            patch.object(chat_api, "working_memory", self.working),
            patch.object(chat_api, "summarizer", self.summarizer),
            patch.object(memory_api, "semantic_memory", self.semantic),
            patch.object(todo_api, "todo_store", self.store),
            patch.object(todo_api, "semantic_memory", self.semantic),
        ]
        for active_patch in self.patches:
            active_patch.start()

    def tearDown(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp.cleanup()

    def save(self, name: str = "材料.pdf") -> Attachment:
        return Attachment.model_validate(attachment_api.save_upload(name, "application/octet-stream", b"fixture content"))

    async def send_file_message(self, text: str, attachment: Attachment, intent: FileChatIntent,
                                replace_file_ids: list[str] | None = None, replace_todo_id: str | None = None):
        with patch.object(chat_api, "classify_file_chat", AsyncMock(return_value=intent)):
            return await chat_api.chat(chat_api.ChatRequest(
                text=text, attachments=[attachment],
                replace_file_ids=replace_file_ids or [], replace_todo_id=replace_todo_id,
            ))

    async def test_ten_file_limit_and_canonical_references(self):
        attachments = [self.save(name) for name in ("报告.pdf", "数据.xlsx", "资料.zip")]
        forged = attachments[0].model_copy(update={
            "path": "../../other-file", "size": 999_999, "mime": "text/plain",
        })
        created = todo_api.create_todo(TodoInput(title="提交材料", attachments=[forged]))
        self.assertEqual(created["attachments"][0]["path"], attachments[0].path)
        self.assertEqual(created["attachments"][0]["size"], len(b"fixture content"))
        self.assertEqual(created["attachments"][0]["mime"], "application/pdf")

        attachments.extend(self.save(f"附件-{index}.txt") for index in range(3, 10))
        eleventh = self.save("额外.txt")
        self.assertEqual(len(TodoInput(title="正好十个", attachments=attachments).attachments), 10)
        self.assertEqual(len(memory_api.EntryRequest(text="记忆", attachments=attachments).attachments), 10)
        with self.assertRaises(ValidationError):
            TodoInput(title="附件过多", attachments=attachments + [eleventh])
        with self.assertRaises(ValidationError):
            chat_api.ChatRequest(text="创建待办", attachments=attachments + [eleventh])
        with self.assertRaises(ValidationError):
            memory_api.EntryRequest(text="记忆", attachments=attachments + [eleventh])
        with self.assertRaises(HTTPException) as import_limit:
            await importer_api.import_commit(importer_api.ImportCommitRequest(items=[{
                "text": "记忆", "attachments": [a.model_dump() for a in attachments + [eleventh]],
            }]))
        self.assertEqual(import_limit.exception.status_code, 422)
        with self.assertRaises(ValueError):
            attachment_api.canonicalize_attachments([attachments[0], attachments[0]])
        with self.assertRaises(HTTPException) as missing:
            todo_api.create_todo(TodoInput(title="不存在的附件", attachments=[Attachment(
                file_id="deadbeef", filename="missing.pdf", path="attachments/missing.pdf",
            )]))
        self.assertEqual(missing.exception.status_code, 422)

    async def test_recurring_todo_inherits_file_refs(self):
        attachment = self.save("每周材料.pptx")
        item = self.store.create(TodoInput(
            title="每周提交", due_at=date.today().isoformat(), repeat="weekly", attachments=[attachment],
        ))
        result = todo_api.complete_todo(item.id)
        self.assertEqual(result["completed"]["status"], "completed")
        self.assertEqual(result["next"]["attachments"][0]["file_id"], attachment.file_id)
        self.assertEqual(len(self.store.list("all")), 2)

    async def test_streaming_upload_accepts_file_over_old_limit(self):
        with tempfile.TemporaryFile() as source:
            chunk = b"x" * (1024 * 1024)
            for _ in range(21):
                source.write(chunk)
            source.seek(0)
            meta = await attachment_api.save_upload_stream(UploadFile(file=source, filename="大文件.zip"))
        path = attachment_api.find_file(meta["file_id"])
        self.assertEqual(meta["size"], 21 * 1024 * 1024)
        self.assertTrue(path.exists())
        self.assertEqual(path.stat().st_size, meta["size"])
        self.assertEqual(list(self.attachment_dir.rglob("*.part")), [])

    async def test_file_archive_keeps_large_original_without_parsing_all_bytes(self):
        with tempfile.TemporaryFile() as source:
            chunk = b"z" * (1024 * 1024)
            for _ in range(21):
                source.write(chunk)
            source.seek(0)
            draft = {"title": "大文件", "attachments": []}
            with patch.object(importer_api, "_file_draft", AsyncMock(return_value=draft)) as make_draft:
                result = await importer_api.import_files([UploadFile(file=source, filename="archive.zip")])
        self.assertEqual(result["count"], 1)
        self.assertEqual(make_draft.await_args.args[1], b"")
        saved_attachment = make_draft.await_args.args[2]
        self.assertEqual(saved_attachment["size"], 21 * 1024 * 1024)
        self.assertTrue(attachment_api.find_file(saved_attachment["file_id"]).exists())

    async def test_safe_preview_and_download_headers(self):
        pdf = self.save("报告.pdf")
        preview = await attachment_api.download_attachment(pdf.file_id, inline=True)
        download = await attachment_api.download_attachment(pdf.file_id)
        self.assertTrue(preview.headers["content-disposition"].startswith("inline"))
        self.assertTrue(download.headers["content-disposition"].startswith("attachment"))
        self.assertEqual(preview.headers["x-content-type-options"], "nosniff")

        archive = self.save("资料.zip")
        archive_view = await attachment_api.download_attachment(archive.file_id, inline=True)
        self.assertTrue(archive_view.headers["content-disposition"].startswith("attachment"))

    async def test_chat_creates_attached_todo_and_linked_memory(self):
        attachment = self.save("项目计划.docx")
        intent = FileChatIntent(action="create_todo", todo=TodoInput(
            title="提交项目计划", due_at="2026-10-12", priority="high",
        ))
        reply = await self.send_file_message("创建待办：10 月 12 日提交项目计划", attachment, intent)
        self.assertTrue(reply.todo_changed)
        self.assertTrue(reply.attachments_consumed)
        item = self.store.list()[0]
        self.assertEqual(item.attachments[0].file_id, attachment.file_id)
        self.assertEqual(item.memory_id, self.semantic.items[0].id)
        self.assertEqual(self.semantic.items[0].metadata["todo_id"], item.id)
        self.assertEqual(self.semantic.items[0].attachments[0].file_id, attachment.file_id)
        self.assertEqual(len(reply.recall["semantic"]), 1)
        self.assertEqual(self.summarizer.skips, 1)

    async def test_chat_attaches_to_existing_todo_and_enforces_total_limit(self):
        item = self.store.create(TodoInput(title="整理申请资料"))
        first_ten = [self.save(f"资料-{n}.txt") for n in range(10)]
        eleventh = self.save("资料-10.txt")
        intent = FileChatIntent(action="attach_existing_todo", todo_id=item.id)
        for attachment in first_ten:
            reply = await self.send_file_message("把文件加到整理申请资料待办", attachment, intent)
            self.assertTrue(reply.attachments_consumed)
        updated = self.store.get(item.id)
        self.assertEqual(len(updated.attachments), 10)
        self.assertEqual(len(self.semantic.items), 1)
        self.assertEqual([a.file_id for a in self.semantic.items[0].attachments],
                         [a.file_id for a in first_ten])

        rejected = await self.send_file_message("再加这个文件", eleventh, intent)
        self.assertFalse(rejected.attachments_consumed)
        self.assertFalse(rejected.todo_changed)
        self.assertEqual(rejected.replacement["required"], 1)
        self.assertEqual(len(rejected.replacement["attachments"]), 10)
        self.assertEqual(len(self.store.get(item.id).attachments), 10)
        self.assertEqual(len(self.semantic.items[0].attachments), 10)

        wrong_target = await self.send_file_message("再加这个文件", eleventh, intent,
                                                    [first_ten[0].file_id], "other-todo")
        self.assertFalse(wrong_target.attachments_consumed)
        self.assertFalse(wrong_target.todo_changed)
        self.assertEqual(len(self.store.get(item.id).attachments), 10)

        old_path = attachment_api.find_file(first_ten[0].file_id)
        replaced = await self.send_file_message("再加这个文件", eleventh, intent,
                                                [first_ten[0].file_id], item.id)
        self.assertTrue(replaced.attachments_consumed)
        self.assertTrue(replaced.todo_changed)
        current = self.store.get(item.id).attachments
        self.assertEqual(len(current), 10)
        self.assertNotIn(first_ten[0].file_id, [a.file_id for a in current])
        self.assertIn(eleventh.file_id, [a.file_id for a in current])
        self.assertEqual([a.file_id for a in self.semantic.items[0].attachments], [a.file_id for a in current])
        self.assertFalse(old_path.exists())

    async def test_chat_can_create_standalone_attached_memory(self):
        attachment = self.save("证书.pdf")
        intent = FileChatIntent(action="create_memory", title="获奖证书", category="honor", text="这是我的获奖证书")
        reply = await self.send_file_message("记住这份获奖证书", attachment, intent)
        self.assertFalse(reply.todo_changed)
        self.assertTrue(reply.attachments_consumed)
        self.assertEqual(self.store.list("all"), [])
        self.assertEqual(len(self.semantic.items), 1)
        memory = self.semantic.items[0]
        self.assertEqual((memory.category, memory.text), ("honor", "这是我的获奖证书"))
        self.assertEqual(memory.attachments[0].file_id, attachment.file_id)

    async def test_manual_remove_syncs_memory_and_deletes_unreferenced_file(self):
        attachment = self.save("草稿.docx")
        item = self.store.create(TodoInput(title="修改草稿", attachments=[attachment]))
        await todo_memory.ensure_todo_memory(item)
        path = attachment_api.find_file(attachment.file_id)
        self.assertTrue(path.exists())

        updated = await todo_api.update_todo(item.id, TodoPatch(attachments=[]))
        self.assertEqual(updated["attachments"], [])
        self.assertEqual(self.semantic.items[0].attachments, [])
        self.assertFalse(path.exists())

    async def test_delete_recycles_linked_memory_and_retains_recoverable_files(self):
        private = self.save("仅此待办.pdf")
        private_todo = self.store.create(TodoInput(title="私有附件", attachments=[private]))
        await todo_memory.ensure_todo_memory(private_todo)
        private_path = attachment_api.find_file(private.file_id)
        await todo_api.delete_todo(private_todo.id)
        self.assertIsNone(self.store.get(private_todo.id))
        self.assertEqual(self.semantic.items, [])
        self.assertTrue(private_path.exists())
        self.assertEqual(len(self.store.database.read('recycle.bin')),1)

        shared = self.save("共享附件.zip")
        first = self.store.create(TodoInput(title="待办一", attachments=[shared]))
        second = self.store.create(TodoInput(title="待办二", attachments=[shared]))
        await todo_memory.ensure_todo_memory(first)
        standalone = MemoryItem(
            memory_type="semantic", storage_tier="long", text="共享的资料", attachments=[shared],
        )
        await self.semantic.write(standalone)
        shared_path = attachment_api.find_file(shared.file_id)

        await todo_api.delete_todo(first.id)
        self.assertTrue(shared_path.exists())
        self.assertEqual([it.id for it in self.semantic.items], [standalone.id])
        await todo_api.delete_todo(second.id)
        self.assertTrue(shared_path.exists())
        await self.semantic.delete(standalone.id)
        await todo_memory.cleanup_unreferenced_files([shared])
        self.assertTrue(shared_path.exists())  # Deleted todos still hold recoverable references.

    async def test_memory_form_removal_only_deletes_files_without_other_references(self):
        private = self.save("独立记忆.pdf")
        memory = await self.semantic.write(MemoryItem(
            memory_type="semantic", storage_tier="long", text="独立资料", attachments=[private],
        ))
        private_path = attachment_api.find_file(private.file_id)
        await memory_api.update_entry(memory.id, memory_api.EntryPatch(attachments=[]))
        self.assertFalse(private_path.exists())

        shared = self.save("待办共享.pdf")
        self.store.create(TodoInput(title="阅读资料", attachments=[shared]))
        memory = await self.semantic.write(MemoryItem(
            memory_type="semantic", storage_tier="long", text="共享资料", attachments=[shared],
        ))
        shared_path = attachment_api.find_file(shared.file_id)
        await memory_api.update_entry(memory.id, memory_api.EntryPatch(attachments=[]))
        self.assertTrue(shared_path.exists())


if __name__ == "__main__":
    unittest.main()

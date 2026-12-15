"""待办与附件记忆块的关联，以及共享附件的安全清理。"""
from __future__ import annotations

import logging

from .api.attachments import find_file
from .memory import semantic_memory
from .memory.schema import Attachment, MemoryItem
from .todos import TodoItem, todo_store


log = logging.getLogger(__name__)


def _todo_text(item: TodoItem) -> str:
    parts = [f"待办事项：{item.title}"]
    if item.notes:
        parts.append(item.notes)
    if item.due_at:
        parts.append("截止时间：" + item.due_at.replace("T", " "))
    if item.time_points:
        parts.append('关键时间：'+'；'.join(p.label+' '+p.at.replace('T',' ') for p in item.time_points))
    parts.append('重要程度：'+{'critical':'最高','high':'高','normal':'普通','low':'低'}[item.priority])
    if item.repeat != "none":
        parts.append("重复周期：" + {"daily": "每天", "weekly": "每周", "monthly": "每月"}[item.repeat])
    parts.append("当前完成状态以待办事项模块为准。")
    return "。".join(parts)


async def ensure_todo_memory(item: TodoItem) -> MemoryItem:
    """为聊天创建或补充的待办保存一条带原文件的档案，重试时不重复写。"""
    existing = next((m for m in await semantic_memory.list_all()
                     if m.id == item.memory_id or m.metadata.get("todo_id") == item.id), None)
    if existing:
        if item.memory_id != existing.id:
            todo_store.link_memory(item.id, existing.id)
        if existing.text != _todo_text(item) or [a.file_id for a in existing.attachments] != [a.file_id for a in item.attachments]:
            await semantic_memory.update(existing.id, {
                "text": _todo_text(item), "attachments": item.attachments,
                "metadata": {**existing.metadata, "title": item.title},
            })
        return existing
    memory = MemoryItem(
        memory_type="semantic", storage_tier="long", category="other",
        text=_todo_text(item), attachments=item.attachments,
        tags=["待办", "附件"] if item.attachments else ["待办"],
        metadata={"title": item.title, "source": "chat", "todo_id": item.id},
        source_id=item.id,
    )
    saved = await semantic_memory.write(memory)
    todo_store.link_memory(item.id, saved.id)
    return saved


async def create_file_memory(*, title: str, text: str, category: str,
                             attachments: list[Attachment], source_id: str) -> MemoryItem:
    """按用户对文件的自然语言说明创建独立档案，不臆测文件内容。"""
    existing = next((m for m in await semantic_memory.list_all()
                     if m.source_id == source_id and m.metadata.get("source") == "chat-file"), None)
    if existing:
        return existing
    item = MemoryItem(
        memory_type="semantic", storage_tier="long", category=category,
        text=text, attachments=attachments,
        tags=["聊天附件"],
        metadata={"title": title, "source": "chat-file"},
        source_id=source_id,
    )
    return await semantic_memory.write(item)


async def sync_todo_memory(item: TodoItem) -> None:
    if not item.memory_id:
        return
    memory = next((m for m in await semantic_memory.list_all() if m.id == item.memory_id), None)
    if not memory:
        return
    metadata = dict(memory.metadata)
    metadata["title"] = item.title
    await semantic_memory.update(item.memory_id, {
        "text": _todo_text(item),
        "attachments": item.attachments,
        "metadata": metadata,
    })


async def cleanup_unreferenced_files(attachments: list[Attachment]) -> None:
    """仅在待办和记忆库都已无引用时删除实体；共享文件保持可下载。"""
    if not attachments:
        return
    used = {a.file_id for item in todo_store.list("all") for a in item.attachments}
    used.update(a.file_id for item in await semantic_memory.list_all() for a in item.attachments)
    from .recycle_bin import held_attachments,live_attachment_ids
    used.update(live_attachment_ids(todo_store.database))
    used.update(a.file_id for a in held_attachments(todo_store.database))
    for attachment in attachments:
        if attachment.file_id in used:
            continue
        path = find_file(attachment.file_id)
        if path is not None:
            try:
                path.unlink()
                from .api.attachments import ATTACH_DIR
                (ATTACH_DIR / '.names' / (attachment.file_id + '.json')).unlink(missing_ok=True)
            except OSError as exc:
                log.warning("unreferenced attachment cleanup failed: %s", exc)

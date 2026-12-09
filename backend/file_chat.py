"""识别聊天附带文件时的写入意图；不触碰待办、记忆或附件存储。"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Literal

from .llm.client import llm_client
from .llm.prompts import FILE_CHAT_INTENT_PROMPT
from .memory.schema import CATEGORIES, MAX_ATTACHMENTS
from .todos import TodoInput, TodoItem, local_now


log = logging.getLogger(__name__)
FileAction = Literal["create_todo", "attach_existing_todo", "create_memory", "create_resume_template", "none"]


@dataclass(frozen=True, slots=True)
class FileChatIntent:
    action: FileAction = "none"
    todo: TodoInput | None = None
    todo_id: str | None = None
    category: str | None = None
    title: str | None = None
    text: str | None = None
    error: bool = False
    reason: str = ""


def _unresolved(reason: str) -> FileChatIntent:
    return FileChatIntent(error=True, reason=reason)


def _load_object(raw: str) -> dict:
    """从模型输出提取 JSON 对象，再做严格字段校验。"""
    value = (raw or "").strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            value = "\n".join(lines[1:-1]).strip()
    match = re.search(r"\{.*\}", value, re.S)
    if not match:
        raise ValueError("意图响应缺少 JSON 对象")
    parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("意图响应不是 JSON 对象")
    return parsed


async def classify_file_chat(
    text: str,
    filenames: list[str],
    candidates: list[TodoItem],
) -> FileChatIntent:
    """只做结构化判别；`candidates` 应为当前未完成待办。

    LLM 返回的待办目标 ID 必须精确命中候选列表。任何解析或校验失败
    都返回 action=none、error=True，调用方应保留用户已选择的文件。
    """
    if not 1 <= len(filenames) <= MAX_ATTACHMENTS:
        return _unresolved(f"一次对话须附带 1～{MAX_ATTACHMENTS} 个文件")
    message = (text or "").strip()
    if not message:
        return _unresolved("请说明要把文件存为待办附件还是记忆")
    if len(message) > 8000:
        return _unresolved("消息过长，无法可靠识别文件操作")

    pending = [item for item in candidates if item.status == "pending"]
    candidate_ids = {item.id for item in pending}
    payload = {
        "now": local_now().strftime("%Y-%m-%d %H:%M %z"),
        "message": message,
        "filenames": [str(name)[:255] for name in filenames],
        "pending_todos": [
            {"id": item.id, "title": item.title, "due_at": item.due_at or ""}
            for item in pending
        ],
    }

    try:
        raw = await llm_client.chat(
            [{"role": "user", "content": FILE_CHAT_INTENT_PROMPT + json.dumps(payload, ensure_ascii=False)}],
            temperature=0,
            max_tokens=380,
        )
        parsed = _load_object(raw)
        action = parsed.get("action")

        if action == "create_todo":
            values = parsed.get("todo")
            if not isinstance(values, dict):
                raise ValueError("缺少待办字段")
            todo = TodoInput(
                title=values.get("title") or "",
                notes=values.get("notes") or "",
                due_at=values.get("due_at") or None,
                priority=values.get("priority") or "normal",
                repeat=values.get("repeat") or "none",
            )
            return FileChatIntent(action="create_todo", todo=todo)

        if action == "attach_existing_todo":
            todo_id = parsed.get("todo_id")
            if not isinstance(todo_id, str) or todo_id not in candidate_ids:
                return _unresolved("未能确定要附加文件的未完成待办")
            return FileChatIntent(action="attach_existing_todo", todo_id=todo_id)

        if action == "create_memory":
            memory = parsed.get("memory")
            if not isinstance(memory, dict):
                raise ValueError("缺少记忆字段")
            category = memory.get("category")
            title = memory.get("title")
            body = memory.get("text")
            if (
                category not in CATEGORIES
                or not isinstance(title, str) or not title.strip() or len(title.strip()) > 180
                or not isinstance(body, str) or not body.strip() or len(body.strip()) > 4000
            ):
                raise ValueError("记忆字段无效")
            return FileChatIntent(
                action="create_memory", category=category,
                title=title.strip(), text=body.strip(),
            )

        if action == "create_resume_template":
            # 简历文件/模板包 → 生成空白模板并存入模板市场；正文处理在 api/chat.py 分支完成。
            return FileChatIntent(action="create_resume_template")

        return _unresolved("无法确定要把文件保存到待办还是记忆")
    except Exception as exc:
        log.warning("file chat intent unresolved: %s", exc)
        return _unresolved("文件操作识别失败，请明确说明目标后重试")

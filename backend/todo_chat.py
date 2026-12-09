"""聊天里的待办意图：结构化新增与实时状态查询。"""
from __future__ import annotations

import logging
import re

from .llm.client import llm_client
from .llm.prompts import TODO_CAPTURE_PROMPT
from .todos import TodoBatch, TodoItem, is_overdue, local_now, todo_store
from .resumegen import parse_json


log = logging.getLogger(__name__)


def todo_query_kind(text: str) -> str | None:
    if explicit_todo_request(text):
        return None
    q = re.sub(r"\s+", "", text).lower()
    if not q:
        return None
    if ("逾期" in q or "过期" in q) and ("哪些" in q or "有什么" in q or "列" in q or "吗" in q or "查看" in q):
        return "overdue"
    if ("今天" in q or "今日" in q) and ("做什么" in q or "要做" in q or "待办" in q or "任务" in q):
        return "today"
    if ("已完成" in q or "完成了" in q) and ("哪些" in q or "什么" in q or "列" in q or "记录" in q):
        return "completed"
    todo_words = ("待办", "任务", "事项", "没完成", "未完成", "还没做", "还要做", "需要做", "要办", "该办", "要处理", "得做")
    ask_words = ("哪些", "什么", "啥", "还有", "列", "查看", "告诉我", "盘点", "有没有")
    if any(w in q for w in todo_words) and any(w in q for w in ask_words):
        return "pending"
    return None


def _display(item: TodoItem) -> str:
    bits = [f"**{item.title}**"]
    if item.due_at:
        bits.append("截止：`" + item.due_at.replace("T", " ") + "`")
    if item.priority == 'critical':bits.append('最高重要级')
    elif item.priority == "high":
        bits.append("高优先级")
    if item.repeat != "none":
        bits.append({"daily": "每天", "weekly": "每周", "monthly": "每月"}[item.repeat] + "重复")
    if item.attachments:
        bits.append("附件：" + "、".join(a.filename for a in item.attachments))
    if is_overdue(item):
        bits.append("已逾期")
    return " · ".join(bits)


def todo_query_answer(kind: str) -> str:
    now = local_now()
    pending = todo_store.list("pending")
    if kind == "completed":
        done = todo_store.list("completed")
        done.sort(key=lambda it: -(it.completed_at or 0))
        if not done:
            return "目前没有已完成的待办记录。"
        return f"已完成 **{len(done)}** 项：\n\n" + "\n".join(f"{i}. {_display(it)}" for i, it in enumerate(done, 1))
    if kind == "overdue":
        items = [it for it in pending if is_overdue(it, now)]
        label = "已逾期"
    elif kind == "today":
        items = [it for it in pending if it.due_at and (it.due_at[:10] == now.date().isoformat() or is_overdue(it, now))]
        label = "今天需处理（含逾期）"
    else:
        items = pending
        label = "未完成"
    if not items:
        return f"目前没有{label}的待办事项。"
    return f"{label}的待办共 **{len(items)}** 项，按截止时间排列：\n\n" + "\n".join(
        f"{i}. {_display(it)}" for i, it in enumerate(items, 1)
    )


def _capture_candidate(text: str) -> bool:
    return any(word in text for word in (
        "待办", "提醒我", "记住", "记得", "别忘", "不要忘", "明天", "后天", "下周", "下个月",
        "每天", "每周", "每月", "计划", "打算", "要做", "需要做", "要提交", "要完成",
    ))


def explicit_todo_request(text: str) -> bool:
    if re.search(r'(不要|别|无需|不用|不必|禁止).{0,6}(创建|新建|添加|生成|存入|存为|保存|记录).{0,15}待办', text):
        return False
    return bool(re.search(r'(创建|新建|添加|生成|安排|加入|列为|整理成|转成|做成|存入|存为|保存|记录|建).{0,15}待办|待办[：:]', text))


def _explicit_capture(text: str) -> bool:
    return explicit_todo_request(text) or any(word in text for word in ("提醒我", "记住", "帮我记", "别忘", "不要忘"))


async def maybe_capture_todos(text: str, source_id: str) -> tuple[list[TodoItem], bool]:
    """Extract all actionable requirements; never claim creation after a failed parse."""
    if not _capture_candidate(text):
        return [], False
    explicit = _explicit_capture(text)
    try:
        raw = await llm_client.chat(
            [{"role": "user", "content": TODO_CAPTURE_PROMPT.format(
                now=local_now().strftime("%Y-%m-%d %H:%M %z"), text=text,
            )}],
            temperature=0, max_tokens=2400,
        )
        parsed = parse_json(raw)
        if parsed.get("create") is not True:
            return [], explicit_todo_request(text)
        incoming = parsed.get('items')
        if incoming is None:  # Compatibility with older single-todo model responses.
            incoming = [parsed]
        data = TodoBatch(items=[{**item, 'due_at': item.get('due_at') or None,
            'attachments': []} for item in incoming])
        return todo_store.create_many(data.items, source='chat', source_id=source_id), False
    except Exception as exc:
        log.warning("todo capture skipped: %s", exc)
        return [], explicit


async def maybe_capture_todo(text: str, source_id: str) -> tuple[TodoItem | None, bool]:
    items, failed = await maybe_capture_todos(text, source_id)
    return (items[0] if items else None), failed


def capture_answer(item: TodoItem | list[TodoItem]) -> str:
    items = item if isinstance(item, list) else [item]
    rows = [_display(it) + ('\n   ' + it.notes.replace('\n', '\n   ') if it.notes else '') for it in items]
    return f'已加入 **{len(items)}** 项待办：\n\n' + '\n\n'.join(f'{i}. {row}' for i, row in enumerate(rows, 1)) + '\n\n可在「待办事项」页编辑或标记完成。'

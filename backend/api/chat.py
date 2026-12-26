"""/api/chat 主入口。

流程：写 working → 检索 → 调 LLM → 写 working(assistant) → 增量固化记忆。
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .attachments import canonicalize_attachments
from ..file_chat import classify_file_chat
from ..memory.schema import Attachment, MAX_ATTACHMENTS, MemoryItem
from ..memory import (
    retriever,
    semantic_memory,
    summarizer,
    working_memory,
)
from ..todo_chat import capture_answer, maybe_capture_todos, todo_query_answer, todo_query_kind
from ..news_chat import news_request, query_news, news_answer
from ..todo_memory import cleanup_unreferenced_files, create_file_memory, ensure_todo_memory, sync_todo_memory
from ..todos import TodoPatch, todo_store


log = logging.getLogger(__name__)
router = APIRouter()


class ChatRequest(BaseModel):
    text: str
    attachments: list[Attachment] = Field(default_factory=list)
    replace_file_ids: list[str] = Field(default_factory=list, max_length=MAX_ATTACHMENTS)
    replace_todo_id: str | None = None


class ChatResponse(BaseModel):
    answer: str
    recall: dict
    consolidated: dict = {}
    error: str | None = None
    todo_changed: bool = False
    attachments_consumed: bool = True
    replacement: dict | None = None


def _attachment_names(attachments: list[Attachment]) -> str:
    return "、".join(a.filename for a in attachments)


async def _handle_file_message(text: str, attachments: list[Attachment], source_id: str,
                               replace_file_ids: list[str], replace_todo_id: str | None):
    """带文件聊天分流，返回回答、档案、待办变更、文件已关联、替换请求。"""
    if not text.strip():
        return "请补充一句话，说明这些文件要关联到哪项待办，或要保存成什么记忆。", None, False, False, None
    intent = await classify_file_chat(text, [a.filename for a in attachments], todo_store.list("pending"))
    if replace_todo_id and (intent.action != "attach_existing_todo" or intent.todo_id != replace_todo_id):
        return "目标待办已变化，请重新发送并选择替换对象。", None, False, False, None
    if replace_file_ids and not replace_todo_id:
        return "缺少待办替换目标，请重新选择旧附件。", None, False, False, None
    if intent.action == "create_todo" and intent.todo:
        data = intent.todo.model_copy(update={"attachments": attachments})
        item = todo_store.create(data, source="chat", source_id=source_id)
        try:
            memory = await ensure_todo_memory(item)
            answer = f"已创建待办 **{item.title}**，并把 {_attachment_names(attachments)} 同步存入关联记忆块。"
            return answer, memory, True, True, None
        except Exception as exc:
            log.warning("linked todo memory failed: %s", exc)
            return f"已创建待办 **{item.title}**，文件已关联到待办；记忆块暂时保存失败，可在待办页查看文件。", None, True, True, None
    if intent.action == "attach_existing_todo" and intent.todo_id:
        item = todo_store.get(intent.todo_id)
        if item is None or item.status != "pending":
            return "目标待办已不存在，请重新指定待办事项。", None, False, False, None
        existing_ids = {a.file_id for a in item.attachments}
        new_files = [a for a in attachments if a.file_id not in existing_ids]
        overflow = max(0, len(item.attachments) + len(new_files) - MAX_ATTACHMENTS)
        remove_ids = set(replace_file_ids)
        if len(remove_ids) != len(replace_file_ids) or not remove_ids.issubset(existing_ids) or (remove_ids and not overflow):
            return "替换的旧附件已变化，请重新发送文件并选择替换对象。", None, False, False, None
        if len(remove_ids) > overflow:
            return "选择替换的旧附件数量过多，请重新选择。", None, False, False, None
        removed = [a for a in item.attachments if a.file_id in remove_ids]
        merged = [a for a in item.attachments if a.file_id not in remove_ids] + new_files
        if len(merged) > MAX_ATTACHMENTS:
            replacement = {
                "todo_id": item.id,
                "title": item.title,
                "required": len(merged) - MAX_ATTACHMENTS,
                "attachments": [a.model_dump() for a in item.attachments if a.file_id not in remove_ids],
            }
            return f"「{item.title}」的附件已满，请选择要替换的旧文件。", None, False, False, replacement
        updated = todo_store.update(item.id, TodoPatch(attachments=merged))
        if updated is None:
            return "目标待办已不存在，请重新指定待办事项。", None, False, False, None
        try:
            if updated.memory_id:
                await sync_todo_memory(updated)
                memory = next((m for m in await semantic_memory.list_all() if m.id == updated.memory_id), None)
                if memory is None:
                    memory = await ensure_todo_memory(updated)
            else:
                memory = await ensure_todo_memory(updated)
            await cleanup_unreferenced_files(removed)
            return f"已为待办 **{updated.title}** 添加 {_attachment_names(attachments)}，并同步到关联记忆块。", memory, True, True, None
        except Exception as exc:
            log.warning("linked todo memory update failed: %s", exc)
            return f"文件已添加到待办 **{updated.title}**；关联记忆块暂时未能同步。", None, True, True, None
    if intent.action == "create_memory" and intent.text.strip():
        try:
            memory = await create_file_memory(
                title=intent.title, text=intent.text, category=intent.category,
                attachments=attachments, source_id=source_id,
            )
            return f"已将 **{intent.title}** 和 {_attachment_names(attachments)} 存入记忆库。", memory, False, True, None
        except Exception as exc:
            log.warning("chat file memory failed: %s", exc)
            return "文件尚未存入记忆库，保存时出现错误；请重试或在记忆库手动添加。", None, False, False, None
    if intent.action == "create_resume_template":
        # 简历文件/模板包 → AI 推测版式 → 空白模板存入模板市场（对方简历正文不保留）。
        from .resume import generate_templates_from_attachments
        count, names = await generate_templates_from_attachments(attachments)
        if count:
            shown = "、".join(f"**{n}**" for n in names)
            return (f"已根据文件生成 {count} 套简历模板：{shown}，"
                    "空白模板已存入「AI 简历 → 模板市场」，打开即可选用。"), None, False, True, None
        return ("这些文件没能生成简历模板：只支持模板包 ZIP 或含文字的 PDF/Word/txt 简历，"
                "且需要已在「设置」里配置模型。文件已保留，可补充说明后重试。"), None, False, False, None
    return "我还不能确定这些文件应保存到哪项待办或记忆；请写明“创建待办：…”、“把文件加到待办：…”或“记住：…”。", None, False, False, None


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    try:
        attachments = canonicalize_attachments(req.attachments,limit=None)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    # 1. 写 working（用户输入）
    user_item = await working_memory.write(MemoryItem(
        memory_type="working",
        storage_tier="short",
        text=req.text,
        metadata={"role": "user", "attachment_names": [a.filename for a in attachments]},
    ))

    if attachments:
        answer, memory, todo_changed, consumed, replacement = await _handle_file_message(
            req.text, attachments, user_item.id, req.replace_file_ids, req.replace_todo_id,
        )
        await working_memory.write(MemoryItem(
            memory_type="working", storage_tier="short", text=answer,
            metadata={"role": "assistant"},
        ))
        summarizer.skip_current()
        await summarizer.maybe_run()
        return ChatResponse(
            answer=answer,
            recall={"working": [], "episodic": [], "semantic": [memory.model_dump()] if memory else []},
            consolidated={"archive": 1} if memory else {},
            todo_changed=todo_changed,
            attachments_consumed=consumed,
            replacement=replacement,
        )

    # 待办按独立状态库实时查询；已完成事项不会被历史摘要误召回。
    kind = todo_query_kind(req.text)
    news = news_request(req.text)
    direct_answer = todo_query_answer(kind) if kind else None
    if news is not None:
        try:
            direct_answer = news_answer(await query_news(news))
        except ValueError as exc:
            direct_answer = f'本次AI热点查询未完成：{exc}。请稍后重试或到「AI 热点」查看。'
    todo_changed = False
    if direct_answer is None:
        captured, failed = await maybe_capture_todos(req.text, user_item.id)
        if captured:
            direct_answer = capture_answer(captured)
            todo_changed = True
        elif failed:
            direct_answer = "这条待办未能可靠解析并保存；请在「待办事项」页手动添加，或补充明确的事项与时间后重试。"
    if direct_answer is not None:
        await working_memory.write(MemoryItem(
            memory_type="working", storage_tier="short", text=direct_answer,
            metadata={"role": "assistant"},
        ))
        summarizer.skip_current()
        await summarizer.maybe_run()
        return ChatResponse(
            answer=direct_answer,
            recall={"working": [], "episodic": [], "semantic": []},
            consolidated={},
            todo_changed=todo_changed,
        )

    # 2. 检索 + 调 LLM
    result = await retriever.answer(req.text)
    answer = result["answer"]
    recall = {k: [it.model_dump() for it in v] for k, v in result["recall"].items()}

    # 3. 写 working（assistant 回复）
    await working_memory.write(MemoryItem(
        memory_type="working",
        storage_tier="short",
        text=answer,
        metadata={"role": "assistant"},
    ))

    # 4. 固化记忆：增量抽取（fact upsert / archive 新条目）+ 按需情景摘要
    consolidated = await summarizer.consolidate()
    await summarizer.maybe_run()

    return ChatResponse(
        answer=answer,
        recall=recall,
        consolidated=consolidated,
        error=result.get("error"),
    )


@router.get('/chat/history')
async def chat_history():
    import asyncio
    from .attachments import display_items
    return await asyncio.to_thread(display_items,[item.model_dump() for item in await working_memory.list_all()])

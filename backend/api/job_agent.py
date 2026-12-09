"""Authenticated, account-scoped job Agent endpoints; no outbound submission tools."""
from __future__ import annotations

import asyncio
import json
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import job_agent as agent
from ..config import config

router = APIRouter(prefix='/job-agent')


class ContinueInput(BaseModel):
    answer: str = Field(default='', max_length=6000)
    category: Literal['project', 'work', 'skill', 'honor', 'info', 'other'] = 'project'
    source_title: str = Field(default='用户补充材料', max_length=100)


def get_task(identity):
    store = agent.TaskStore()
    task = agent.recovered(store, store.get(identity))
    if not task or task.get('kind') is not None:
        raise HTTPException(404, '任务不存在')
    return store, task


@router.post('/tasks', status_code=202)
async def create(payload: agent.AgentInput):
    cfg = config.get_llm_cfg()
    if not cfg.get('base_url') or not cfg.get('api_key'):
        raise HTTPException(400, '请先在设置中配置文字模型')
    try:
        return agent.create_task(payload)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get('/tasks')
async def list_tasks():
    store = agent.TaskStore()
    tasks = [agent.recovered(store, task) for task in store.all() if task.get('kind') is None]
    return {'tasks': [{k: t[k] for k in ('id', 'input', 'status', 'created_at', 'updated_at', 'error', 'resume_id', 'todo_ids')} for t in tasks]}


@router.get('/tasks/{identity}')
async def detail(identity: str):
    _, task = get_task(identity)
    return task


@router.post('/tasks/{identity}/continue', status_code=202)
async def continue_task(identity: str, payload: ContinueInput):
    store, task = get_task(identity)
    if task['status'] not in ('waiting_input', 'paused', 'failed', 'interrupted'):
        raise HTTPException(409, '当前任务无法继续')
    if any(key[0] == str(store.path.resolve()) for key in agent.ACTIVE):
        raise HTTPException(409, '当前账号已有 Agent 任务正在执行')
    if task['status'] == 'waiting_input' and not payload.answer.strip():
        raise HTTPException(422, '请回答 Agent 的问题后继续')
    if payload.answer.strip():
        if len(task['answers']) >= 15:
            raise HTTPException(422, '本任务已补充 15 次，请整理材料后创建新任务')
        answer = payload.answer.strip()
        task['answers'].append({'question': task['question'], 'answer': answer})
        sid = 'user-' + str(len(task['answers']))
        task['sources'][sid] = {'id': sid, 'text': answer, 'category': payload.category,
                                'title': payload.source_title.strip() or '用户补充材料', 'event_time': ''}
        task['materials'] = None
        task['verification'] = None
    if task['calls'] >= 90:
        raise HTTPException(409, '本任务已达到 90 次规划上限，请整理材料后创建新任务')
    agent.launch(store, task)
    return task


@router.post('/tasks/{identity}/cancel')
async def cancel(identity: str):
    store, task = get_task(identity)
    if task['status'] == 'completed':
        raise HTTPException(409, '任务已完成')
    runner = agent.ACTIVE.get(agent.task_key(store, identity))
    task['status'] = 'cancelled'
    agent.event(task, 'cancel', '用户取消任务，已保存的记录保留')
    store.save(task)
    if runner:
        runner.cancel()
        try:
            await runner
        except asyncio.CancelledError:
            pass
    return task


def ready(identity):
    store, task = get_task(identity)
    if task['status'] != 'completed':
        raise HTTPException(409, '请等待 Agent 完成材料准备')
    return store, task


@router.post('/tasks/{identity}/resume')
async def save_resume(identity: str, payload: dict):
    store, task = ready(identity)
    if not payload.get('plan_id'):
        if task.get('resume_id'):
            return {'resume_id': task['resume_id']}
        raise HTTPException(422, '请先查看岗位素材方案，确认取舍后保存；旧页面请刷新')
    try:
        from ..resume_roles import load_plan, SelectionInput, save_plan
        plan = load_plan(payload['plan_id'])
        if plan.get('job_task_id') != identity:
            raise ValueError('素材方案不属于本申请任务')
        result = await save_plan(plan['id'], SelectionInput.model_validate(payload))
        rid = result['resume_id']
        task['resume_id'] = rid
        agent.event(task, 'save_resume', '按已确认的岗位素材保存独立简历')
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    store.save(task)
    return {'resume_id': rid}


@router.post('/tasks/{identity}/resume-plan')
async def prepare_resume_plan(identity: str):
    store, task = ready(identity)
    _, issues = agent.validate_materials(task, task['materials'])
    if issues or not (task.get('verification') or {}).get('passed'):
        raise HTTPException(422, '请先完成引文核对')
    from ..resume_roles import create_plan, load_plan, plan_path, PlanInput
    from .resume import _atomic_write_json
    try:
        plan = await create_plan(PlanInput(title=task['input']['title'], jd=task['input']['jd'],
                                         direction=task['input']['direction']), base=agent.resume_materials(task))
        saved = load_plan(plan['id']); saved['job_task_id'] = identity
        _atomic_write_json(plan_path(plan['id']), saved)
        return plan
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post('/tasks/{identity}/todos')
async def save_todos(identity: str):
    store, task = ready(identity)
    try:
        ids = agent.save_todos(task)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    store.save(task)
    return {'todo_ids': ids}


@router.get('/tasks/{identity}/download')
async def download(identity: str):
    _, task = get_task(identity)
    # A portable local artifact, including facts and their provenance, not executable instructions.
    return Response(json.dumps(task, ensure_ascii=False, indent=2), media_type='application/json',
                    headers={'Content-Disposition': f'attachment; filename="job-agent-{task["id"]}.json"'})


@router.post('/extract-jd')
async def extract_jd(file: UploadFile = File(...)):
    from .importer import _extract_text_bytes
    if not (file.filename or '').lower().endswith(('.txt', '.md', '.docx', '.pdf')):
        raise HTTPException(422, '支持 TXT、Markdown、Word 和文字型 PDF')
    raw = await file.read(5 * 1024 * 1024 + 1)
    if not raw or len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, '请选择非空且不超过 5MB 的岗位文档')
    try:
        text = await asyncio.to_thread(_extract_text_bytes, file.filename, raw)
    except Exception:
        raise HTTPException(422, '无法解析该文档，请粘贴岗位要求') from None
    if not text.strip():
        raise HTTPException(422, '没有提取到文字；扫描文件请手动粘贴岗位要求')
    if len(text) > 16000:
        raise HTTPException(422, '文档超过 16000 字，请粘贴与岗位相关的部分')
    return {'text': text}

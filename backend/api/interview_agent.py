"""Authenticated interview actions. Every answer is checkpointed before model execution."""
import asyncio
import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import interview_agent as agent, job_agent as jobs
from ..config import config

router = APIRouter(prefix='/interview-agent')


class CreateInput(BaseModel):
    title: str = Field(default='', max_length=100)
    jd: str = Field(default='', max_length=16000)
    rounds: int = Field(default=5, ge=3, le=12)
    job_task_id: str = Field(default='', max_length=100)
    resume_id: str = Field(default='', max_length=100)


class AnswerInput(BaseModel):
    answer: str = Field(min_length=2, max_length=6000)


class NextInput(BaseModel):
    mode: str = Field(pattern='^(next|follow_up)$', default='next')


class RetryInput(BaseModel):
    round: int = Field(ge=1, le=12)


@router.get('/capabilities')
async def capabilities():
    return {'version': 3, 'review_gate': True, 'follow_up': True, 'retry': True, 'summary': True}


def get_task(identity):
    store = jobs.TaskStore()
    task = store.get(identity)
    if not task or task.get('kind') != 'interview':
        raise HTTPException(404, '面试不存在')
    task = jobs.recovered(store, task)
    if task['status'] == 'completed':
        task['report'] = agent.report(task)
    task['comparison'] = agent.comparison(task)
    return store, task


def idle(store, task):
    if any(key[0] == str(store.path.resolve()) for key in jobs.ACTIVE):
        raise HTTPException(409, '当前账号已有 Agent 正在执行，请等待或取消')
    if task['calls'] >= 120:
        raise HTTPException(409, '面试规划已达到上限，请创建新面试')


@router.post('/tasks', status_code=202)
async def create(payload: CreateInput):
    cfg = config.get_llm_cfg()
    if not cfg.get('base_url') or not cfg.get('api_key'):
        raise HTTPException(400, '请先在设置中配置文字模型')
    try:
        return agent.create(payload.model_dump(exclude={'job_task_id', 'resume_id'}),
                            payload.job_task_id, payload.resume_id)
    except ValueError:
        raise HTTPException(422, '请检查岗位要求、轮次、简历和求职任务；当前账号同时只能执行一个 Agent') from None


@router.get('/tasks')
async def list_tasks():
    store = jobs.TaskStore()
    rows = [jobs.recovered(store, t) for t in store.all() if t.get('kind') == 'interview']
    return {'tasks': [{**{k: t[k] for k in ('id', 'input', 'status', 'created_at', 'error')},
                       'practice_only': bool(t.get('practice_only'))} for t in rows]}


@router.get('/tasks/{identity}')
async def detail(identity: str):
    return get_task(identity)[1]


@router.post('/tasks/{identity}/answer', status_code=202)
async def answer(identity: str, payload: AnswerInput):
    store, task = get_task(identity)
    idle(store, task)
    if task['status'] != 'waiting_input' or not task['turns'] or task['turns'][-1]['answer']:
        raise HTTPException(409, '当前没有待回答的问题，请刷新面试')
    if len(payload.answer.strip()) < 2:
        raise HTTPException(422, '请至少输入两个字符；不会时可以直接说明')
    task['turns'][-1]['answer'] = payload.answer.strip()
    jobs.event(task, 'answer', f'第 {len(task["turns"])} 题回答已保存')
    agent.launch(store, task)
    return task


@router.post('/tasks/{identity}/continue', status_code=202)
async def continue_task(identity: str):
    store, task = get_task(identity)
    idle(store, task)
    if task['status'] not in ('failed', 'interrupted', 'paused'):
        raise HTTPException(409, '当前面试无需恢复')
    # A persisted unanswered question is reused, never silently replaced on restart.
    if task['turns'] and not task['turns'][-1]['answer'] and not task.get('end_requested'):
        task.update(status='waiting_input', error='', question=task['turns'][-1]['question'])
        store.save(task)
    elif task['turns'] and task['turns'][-1].get('review') and not task.get('end_requested'):
        task.update(status='waiting_review', error='', question='')
        store.save(task)
    else:
        agent.launch(store, task)
    return task


@router.post('/tasks/{identity}/next', status_code=202)
async def next_question(identity: str, payload: NextInput):
    store, task = get_task(identity)
    idle(store, task)
    if task['status'] != 'waiting_review' or not task['turns'] or not task['turns'][-1].get('review'):
        raise HTTPException(409, '请先完成当前回答的反馈，再继续')
    if payload.mode == 'follow_up' and len(task['turns']) >= agent.round_limit(task):
        raise HTTPException(409, '已达到题数上限，请生成总结或创建新面试')
    task['next_preference'] = payload.mode
    jobs.event(task, 'next', '用户选择针对本题追问' if payload.mode == 'follow_up' else '用户选择继续面试')
    agent.launch(store, task)
    return task


@router.post('/tasks/{identity}/retry', status_code=201)
async def retry(identity: str, payload: RetryInput):
    store, task = get_task(identity)
    try:
        return agent.retry(store, task, payload.round)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post('/tasks/{identity}/finish', status_code=202)
async def finish(identity: str):
    store, task = get_task(identity)
    idle(store, task)
    if task['status'] not in ('waiting_input', 'waiting_review', 'failed', 'paused', 'interrupted'):
        raise HTTPException(409, '请等待当前回答处理完成')
    if not any(t['answer'] for t in task['turns']):
        raise HTTPException(422, '至少回答一题后才能生成面试反馈')
    task['end_requested'] = True
    agent.launch(store, task)
    return task


@router.post('/tasks/{identity}/cancel')
async def cancel(identity: str):
    store, task = get_task(identity)
    if task['status'] == 'completed':
        raise HTTPException(409, '面试已完成')
    task['status'] = 'cancelled'
    jobs.event(task, 'cancel', '已取消面试，回答和记录保留在本机')
    store.save(task)
    runner = jobs.ACTIVE.get(jobs.task_key(store, identity))
    if runner:
        runner.cancel()
        try:
            await runner
        except asyncio.CancelledError:
            pass
    return task


@router.post('/tasks/{identity}/todos')
async def todos(identity: str):
    store, task = get_task(identity)
    if task['status'] != 'completed':
        raise HTTPException(409, '请先完成面试')
    ids = agent.save_todos(task)
    store.save(task)
    return {'todo_ids': ids}


@router.get('/tasks/{identity}/download')
async def download(identity: str):
    task = get_task(identity)[1]
    return Response(json.dumps(task, ensure_ascii=False, indent=2), media_type='application/json',
                    headers={'Content-Disposition': f'attachment; filename="interview-{task["id"]}.json"'})

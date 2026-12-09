"""Account-local adaptive interview agent, with checked answer citations."""
from __future__ import annotations

import asyncio
import json
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from . import job_agent as jobs
from .accounts import track_task
from .llm.client import llm_client
from .llm.prompts import INTERVIEW_CONTROL_PROMPT, INTERVIEW_REVIEW_PROMPT
from .resumegen import parse_json
from .todos import TodoInput, todo_store


class InterviewInput(jobs.AgentInput):
    rounds: int = Field(default=5, ge=3, le=12)
    goal: str = Field(default='通过模拟面试发现薄弱点并安排练习', max_length=1000)


class Decision(BaseModel):
    tool: Literal['search_memory', 'ask_question', 'evaluate_answer', 'finish']
    reason: str = Field(min_length=1, max_length=300)
    query: str = Field(default='', max_length=300)
    question: str = Field(default='', max_length=1500)
    topic: str = Field(default='', max_length=100)
    difficulty: Literal['basic', 'intermediate', 'advanced'] = 'basic'


class Finding(BaseModel):
    quote: str = Field(min_length=2, max_length=1500)
    comment: str = Field(min_length=1, max_length=1500)


class Review(BaseModel):
    clarity: Literal['good', 'partial', 'needs_work']
    correctness: Literal['good', 'partial', 'needs_work']
    depth: Literal['good', 'partial', 'needs_work']
    findings: list[Finding] = Field(min_length=1, max_length=6)
    improvement: str = Field(min_length=1, max_length=2000)
    reference_answer: str = Field(min_length=1, max_length=3500)
    practice_title: str = Field(min_length=1, max_length=180)
    practice_notes: str = Field(min_length=1, max_length=1500)


def checked_review(value, answer):
    review = Review.model_validate(value).model_dump()
    if any(len(f['quote'].strip()) < 2 or f['quote'] not in answer or not f['comment'].strip() for f in review['findings']):
        raise ValueError('反馈引文不在本轮回答中')
    if any(not review[k].strip() for k in ('improvement', 'reference_answer', 'practice_title', 'practice_notes')):
        raise ValueError('反馈内容不能为空')
    return review


def validate_turns(turns):
    if not isinstance(turns, list) or len(turns) > 12:
        raise ValueError('面试轮次无效')
    for index, turn in enumerate(turns):
        if not isinstance(turn, dict) or turn.get('number') != index + 1:
            raise ValueError('面试轮次编号无效')
        for key, limit in [('question', 1500), ('topic', 100), ('answer', 6000)]:
            if not isinstance(turn.get(key), str) or len(turn[key]) > limit:
                raise ValueError('面试记录字段无效')
        if len(turn['question'].strip()) < 4 or turn.get('difficulty') not in ('basic', 'intermediate', 'advanced'):
            raise ValueError('面试问题无效')
        if index < len(turns) - 1 and (not turn['answer'] or not turn.get('review')):
            raise ValueError('前一轮面试尚未完成')
        if turn.get('review'):
            checked_review(turn['review'], turn['answer'])


def round_limit(task):
    return 1 if task.get('practice_only') else task['input']['rounds']


def validate_practice(task):
    if not task.get('practice_only'):
        return
    origin = task.get('practice_origin')
    if not isinstance(origin, dict) or not isinstance(origin.get('task_id'), str):
        raise ValueError('重答来源无效')
    baseline = origin.get('turn')
    if not isinstance(baseline, dict) or type(baseline.get('number')) is not int or not 1 <= baseline['number'] <= 12:
        raise ValueError('重答题目无效')
    normalized = {**baseline, 'number': 1}
    validate_turns([normalized])
    if not normalized.get('review') or not normalized['answer']:
        raise ValueError('重答缺少原反馈')
    if len(task['turns']) != 1 or task['turns'][0]['question'] != baseline['question']:
        raise ValueError('重答问题与原题不一致')


def comparison(task):
    if not task.get('practice_only') or not task['turns'][0].get('review'):
        return None
    validate_practice(task)
    before = task['practice_origin']['turn']
    after = task['turns'][0]
    checked_review(after['review'], after['answer'])
    return {'original_round': before['number'], 'question': before['question'],
            'before_answer': before['answer'], 'after_answer': after['answer'],
            'before_review': before['review'], 'after_review': after['review'],
            'dimensions': [{'dimension': k, 'before': before['review'][k], 'after': after['review'][k]}
                           for k in ('clarity', 'correctness', 'depth')]}


def available(task):
    turns = task['turns']
    if turns and turns[-1]['answer'] and not turns[-1]['review']:
        return ['evaluate_answer']
    if task.get('end_requested') or len(turns) >= round_limit(task):
        return ['finish']
    tools = ['ask_question']
    if task.get('searches', 0) < 3:
        tools.insert(0, 'search_memory')
    return tools


def report(task):
    reviewed = [t for t in task['turns'] if t.get('review')]
    if not reviewed:
        raise ValueError('至少完成一题后才能生成反馈')
    for turn in reviewed:
        checked_review(turn['review'], turn['answer'])
    strengths, gaps, practice = [], [], []
    for t in reviewed:
        r = t['review']
        good = [k for k in ('clarity', 'correctness', 'depth') if r[k] == 'good']
        weak = [k for k in ('clarity', 'correctness', 'depth') if r[k] != 'good']
        evidence = [{'quote': f['quote'], 'comment': f['comment']} for f in r['findings']]
        base = {'round': t['number'], 'topic': t['topic'] or '综合表达', 'question': t['question']}
        if good:
            strengths.append({**base, 'dimensions': good, 'evidence': evidence})
        if weak:
            gaps.append({**base, 'dimensions': weak, 'evidence': evidence, 'improvement': r['improvement']})
        priority = 'high' if r['correctness'] == 'needs_work' else 'medium' if weak else 'advanced'
        practice.append({'round': t['number'], 'title': r['practice_title'], 'notes': r['practice_notes'],
                         'priority': priority, 'topic': base['topic']})
    practice.sort(key=lambda p: {'high': 0, 'medium': 1, 'advanced': 2}[p['priority']])
    return {'reviewed_rounds': len(reviewed), 'planned_rounds': round_limit(task),
            'early_end': len(reviewed) < round_limit(task), 'strengths': strengths, 'gaps': gaps,
            'practice': practice, 'comparison': comparison(task)}


def retry(store, task, number):
    if task['status'] not in ('completed', 'waiting_review', 'waiting_input', 'paused', 'failed', 'interrupted'):
        raise ValueError('请等待当前处理完成后重答')
    if any(key[0] == str(store.path.resolve()) for key in jobs.ACTIVE):
        raise ValueError('当前账号还有 Agent 正在执行')
    if not 1 <= number <= len(task['turns']):
        raise ValueError('题目不存在')
    baseline = json.loads(json.dumps(task['turns'][number - 1]))
    if not baseline.get('review'):
        raise ValueError('请先完成本题反馈')
    checked_review(baseline['review'], baseline['answer'])
    child = json.loads(json.dumps(task))
    child.update(id=uuid4().hex, created_at=jobs.stamp(), updated_at=jobs.stamp(), status='waiting_input',
                 turns=[{**baseline, 'number': 1, 'answer': '', 'review': None}],
                 events=[], answers=[], calls=0, question=baseline['question'], error='',
                 report=None, comparison=None, materials=None, verification=None, todo_ids=[], resume_id=None,
                 consecutive_errors=0, end_requested=False, searches=3, next_preference='next',
                 practice_only=True, practice_origin={'task_id': task['id'], 'turn': baseline})
    jobs.event(child, 'retry', f'针对原面试第 {number} 题创建独立重答练习，原记录保留')
    store.save(child)
    return child


async def run(store, identity):
    task = store.get(identity)
    stage = '规划面试'
    try:
        for _ in range(10):
            if task['calls'] >= 120:
                raise RuntimeError('规划预算已用尽')
            stage = '规划面试'
            tools = available(task)
            context = {'job': task['input'], 'allowed_tools': tools,
                       'sources': list(task['sources'].values()), 'turns': task['turns'],
                       'end_requested': task.get('end_requested', False),
                       'next_preference': task.get('next_preference', 'next'),
                       'recent_observations': task['events'][-6:], 'schema': Decision.model_json_schema()}
            task['calls'] += 1
            store.save(task)
            try:
                output = await llm_client.chat([
                    {'role': 'system', 'content': INTERVIEW_CONTROL_PROMPT},
                    {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}],
                    temperature=0.2, max_tokens=1400)
                decision = Decision.model_validate(parse_json(output))
                if decision.tool not in tools:
                    raise ValueError('本轮不允许使用该工具')
                stage = {'search_memory': '检索经历', 'ask_question': '提出问题',
                         'evaluate_answer': '评估回答', 'finish': '整理反馈'}[decision.tool]
                jobs.event(task, 'tool.start', '正在' + stage, reason=decision.reason)
                store.save(task)
                if decision.tool == 'search_memory':
                    message = await jobs.search_memory(task, decision.query)
                    task['searches'] += 1
                elif decision.tool == 'ask_question':
                    question = decision.question.strip()
                    if len(question) < 4 or question in [t['question'] for t in task['turns']]:
                        raise ValueError('问题为空或重复')
                    task['turns'].append({'number': len(task['turns']) + 1, 'question': question,
                                          'topic': decision.topic, 'difficulty': decision.difficulty,
                                          'answer': '', 'review': None})
                    task.update(status='waiting_input', question=question)
                    message = question
                elif decision.tool == 'evaluate_answer':
                    turn = task['turns'][-1]
                    payload = {'job': task['input'], 'turn': turn, 'sources': list(task['sources'].values()),
                               'schema': Review.model_json_schema()}
                    output = await llm_client.chat([
                        {'role': 'system', 'content': INTERVIEW_REVIEW_PROMPT},
                        {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
                        temperature=0.1, max_tokens=4000)
                    turn['review'] = checked_review(parse_json(output), turn['answer'])
                    if not task.get('end_requested'):
                        task.update(status='waiting_review', question='')
                    message = f'第 {turn["number"]} 题反馈已生成并核对回答引文'
                else:
                    task['report'] = report(task)
                    task.update(status='completed', error='', question='')
                    message = '面试结束；反馈和练习建议已保存在本机，尚未加入待办'
                jobs.event(task, decision.tool, message, reason=decision.reason)
                task['consecutive_errors'] = 0
            except (ValueError, TypeError):
                task['consecutive_errors'] += 1
                jobs.event(task, 'validation', '问题或反馈格式、引文未通过核对，正在尝试修正')
                if task['consecutive_errors'] >= 3:
                    raise RuntimeError('连续三次输出无效') from None
            store.save(task)
            if task['status'] != 'running':
                return
        task.update(status='paused', error='本轮规划达到上限，请检查记录后继续')
        store.save(task)
    except asyncio.CancelledError:
        current = store.get(identity)
        if current and current['status'] == 'running':
            current.update(status='interrupted', error='面试进度已保存，可以继续')
            store.save(current)
        raise
    except Exception as exc:
        import httpx
        if isinstance(exc, httpx.HTTPStatusError):
            detail = f'模型服务返回 HTTP {exc.response.status_code}，请检查设置和额度'
        elif isinstance(exc, httpx.TimeoutException):
            detail = '模型请求超时，请稍后继续'
        elif isinstance(exc, httpx.RequestError):
            detail = '无法连接模型服务，请检查网络和模型设置'
        else:
            detail = '模型输出或执行未完成，请检查记录后继续'
        task.update(status='failed', error=f'{stage}未完成：{detail}')
        jobs.event(task, 'error', task['error'])
        store.save(task)
    finally:
        jobs.ACTIVE.pop(jobs.task_key(store, identity), None)


def launch(store, task):
    if task['calls'] >= 120:
        raise ValueError('本次面试已达到规划上限，请创建新面试')
    if any(key[0] == str(store.path.resolve()) for key in jobs.ACTIVE):
        raise ValueError('当前账号已有 Agent 正在执行，请等待或取消')
    task.update(status='running', error='', question='', consecutive_errors=0)
    jobs.event(task, 'checkpoint', '继续面试' if task['events'] else '开始面试')
    store.save(task)
    key = jobs.task_key(store, task['id'])
    runner = track_task(asyncio.create_task(run(store, task['id'])), '模拟面试 Agent')
    jobs.ACTIVE[key] = runner
    runner.add_done_callback(lambda done: jobs.ACTIVE.pop(key, None) if jobs.ACTIVE.get(key) is done else None)


def create(payload, job_task_id='', resume_id='', *, launch_now=True):
    store = jobs.TaskStore()
    sources = {}
    if job_task_id:
        original = store.get(job_task_id)
        if not original or original.get('kind') is not None or original['status'] != 'completed':
            raise ValueError('请选择当前账号已完成的求职任务')
        payload = {**payload, 'title': original['input']['title'], 'jd': original['input']['jd'],
                   'direction': original['input']['direction']}
        sources = json.loads(json.dumps(original['sources']))
    value = InterviewInput.model_validate(payload)
    if not value.title.strip() or len(value.jd.strip()) < 20:
        raise ValueError('请填写岗位名称和至少 20 字的岗位要求')
    if resume_id:
        from .api.resume import _read_resume_file, _resume_file
        path = _resume_file(resume_id)
        if not path.is_file():
            raise ValueError('选择的简历不存在')
        state = _read_resume_file(path)['state']
        # Interview context needs professional content, not contact information or pending projects.
        from .resume_layout import section_options
        snapshot = {k: state.get(k, []) for k in ('projects', 'workExperience', 'skills', 'education', 'honors')
                    if section_options(state, k, k)[1]}
        if 'projects' in snapshot:
            snapshot['projects'] = [p for p in snapshot['projects'] if p.get('included') is not False]
        snapshot['customSections'] = [s for s in state.get('customSections', [])
                                       if section_options(state, 'custom:' + s['id'], s.get('title', ''))[1]]
        text = json.dumps(snapshot, ensure_ascii=False)[:12000]
        # Reserve a bounded slot while preserving the original job evidence.
        while len(sources) >= 40 or sum(len(s['text']) for s in sources.values()) + len(text) > 60000:
            sources.pop(next(reversed(sources)))
        sources['resume-snapshot'] = {'id': 'resume-snapshot', 'title': '所选简历的面试快照',
                                      'text': text, 'category': 'project', 'event_time': ''}
    task = {'id': uuid4().hex, 'kind': 'interview', 'input': value.model_dump(),
            'created_at': jobs.stamp(), 'updated_at': jobs.stamp(), 'status': 'created',
            'sources': sources, 'materials': None, 'verification': None, 'events': [], 'answers': [],
            'calls': 0, 'question': '', 'error': '', 'resume_id': None, 'todo_ids': [], 'consecutive_errors': 0,
            'turns': [], 'searches': 0, 'report': None, 'end_requested': False,
            'job_task_id': job_task_id, 'selected_resume_id': resume_id}
    if launch_now:
        launch(store, task)
    else:
        store.save(task)
    return task


def save_todos(task):
    checked = report(task)
    ids = [todo_store.create(TodoInput(title=p['title'], notes=p['notes'],
                            priority={'high':'high', 'medium':'normal', 'advanced':'low'}[p['priority']]), source='manual',
                            source_id=f'interview-agent:{task["id"]}:{p["round"]}').id
           for p in checked['practice']]
    task['todo_ids'] = ids
    jobs.event(task, 'save_todos', f'已保存 {len(ids)} 项练习待办，重复保存不会新增')
    return ids

"""Bounded job-search agent. Tasks and observations stay in account-local SQLite."""
from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from .accounts import track_task
from .llm.client import llm_client
from .llm.prompts import JOB_AGENT_CONTROL_PROMPT, JOB_AGENT_MATERIAL_PROMPT
from .memory import semantic_memory
from .resumegen import LABELS, parse_json, project_missing
from .runtime_paths import DATA_DIR
from .todos import TodoInput, local_now, todo_store


ACTIVE: dict[tuple[str, str], asyncio.Task] = {}
MAX_STEPS = 18


class AgentInput(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    jd: str = Field(min_length=20, max_length=16000)
    goal: str = Field(default="准备岗位简历、匹配分析和一周面试计划", max_length=1000)
    direction: Literal['ai-app', 'algorithm'] = 'ai-app'


class Decision(BaseModel):
    tool: Literal['search_memory', 'build_materials', 'verify_materials', 'request_input', 'finish']
    reason: str = Field(min_length=1, max_length=300)
    query: str = Field(default='', max_length=300)
    question: str = Field(default='', max_length=1000)


class Evidence(BaseModel):
    source_id: str = Field(min_length=1, max_length=100)
    quote: str = Field(min_length=4, max_length=2000)


class Requirement(BaseModel):
    quote: str = Field(min_length=4, max_length=800)
    priority: Literal['must', 'plus']
    evidence: list[Evidence] = Field(default_factory=list, max_length=5)
    assessment: str = Field(min_length=1, max_length=600)


class ResumePoint(Evidence):
    section: Literal['intro', 'work', 'challenge', 'results', 'stack', 'role', 'skill', 'experience', 'honor']


class Preparation(BaseModel):
    day: int = Field(ge=1, le=7)
    title: str = Field(min_length=1, max_length=180)
    notes: str = Field(default='', max_length=1500)


class Materials(BaseModel):
    requirements: list[Requirement] = Field(min_length=1, max_length=16)
    resume_points: list[ResumePoint] = Field(default_factory=list, max_length=40)
    gaps: list[str] = Field(default_factory=list, max_length=15)
    interview_questions: list[str] = Field(min_length=1, max_length=15)
    preparation: list[Preparation] = Field(min_length=1, max_length=14)


def stamp():
    return local_now().isoformat(timespec='seconds')


def prepare_restore(rows):
    """Validate an entire portable snapshot before any selected backup category is written."""
    if not isinstance(rows, list):
        raise ValueError('Agent 任务备份格式无效')
    prepared = []
    seen = set()
    for original in rows:
        row = json.loads(json.dumps(original))
        if not isinstance(row, dict) or not re.fullmatch(r'[a-f0-9]{32}', str(row.get('id', ''))) or row['id'] in seen:
            raise ValueError('Agent 任务 ID 无效或重复')
        seen.add(row['id'])
        if row.get('kind') not in (None, 'interview', 'conversation', 'career'):
            raise ValueError('未知 Agent 类型')
        if row.get('kind') == 'career':
            from .career import restore as restore_career
            datetime.fromisoformat(row['created_at'])
            datetime.fromisoformat(row['updated_at'])
            prepared.append(restore_career(row))
            continue
        if row.get('kind') == 'conversation':
            from .conversation_agent import prepare_restore as restore_conversation
            row = restore_conversation(row)
        elif row.get('kind') == 'interview':
            from .interview_agent import InterviewInput, validate_turns, validate_practice
            row['input'] = InterviewInput.model_validate(row['input']).model_dump()
            validate_turns(row.get('turns'))
            if 'practice_only' in row and type(row['practice_only']) is not bool:
                raise ValueError('重答任务类型无效')
            validate_practice(row)
            if type(row.get('searches')) is not int or not 0 <= row['searches'] <= 3:
                raise ValueError('面试检索次数无效')
            row.update(report=None, end_requested=False)
        else:
            row['input'] = AgentInput.model_validate(row['input']).model_dump()
        datetime.fromisoformat(row['created_at'])
        datetime.fromisoformat(row['updated_at'])
        if not isinstance(row.get('events'), list) or not isinstance(row.get('sources'), dict):
            raise ValueError('Agent 任务记录无效')
        if len(row['sources']) > 100 or sum(len(s['text']) for s in row['sources'].values()) > 100000:
            raise ValueError('Agent 来源材料过大')
        for sid, source in row['sources'].items():
            categories=('info','project','work','skill','honor','other')
            if not isinstance(source, dict) or source.get('id') != sid or source.get('category') not in categories:
                raise ValueError('Agent 来源材料格式无效')
            for key in ('title','text','event_time'):
                if not isinstance(source.get(key), str):
                    raise ValueError('Agent 来源字段无效')
        for entry in row['events']:
            if not isinstance(entry, dict) or any(not isinstance(entry.get(key), str) for key in ('time','tool','message')):
                raise ValueError('Agent 执行记录格式无效')
            if 'reason' in entry and not isinstance(entry['reason'], str):
                raise ValueError('Agent 执行说明无效')
        if not isinstance(row.get('answers'), list) or any(not isinstance(a, dict) or
                not all(isinstance(a.get(k), str) for k in ('question','answer')) for a in row['answers']):
            raise ValueError('Agent 补充回答无效')
        if type(row.get('calls')) is not int or row['calls'] < 0:
            raise ValueError('Agent 规划次数无效')
        row.update(status='interrupted', error='任务来自备份；请检查材料后手动继续',
                   todo_ids=[], resume_id=None, materials=None, verification=None, question='', consecutive_errors=0)
        prepared.append(row)
    return prepared


class TaskStore:
    def __init__(self, path: Path | None = None):
        self.path = path or DATA_DIR / 'agents' / 'tasks.sqlite3'

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=30)
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, body TEXT NOT NULL)')
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, task):
        task['updated_at'] = stamp()
        if task.get('kind') == 'conversation':
            from .conversation_history import upgrade_task
            upgrade_task(task)
        with self.connection() as db:
            db.execute('INSERT INTO tasks VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',
                       (task['id'], json.dumps(task, ensure_ascii=False)))
            if task.get('kind') == 'conversation':
                from .conversation_history import record_task
                record_task(db,task)
            from . import stream_journal
            stream_state=stream_journal.record_task(db,self,task)
        stream_journal.publish(self,task['id'],stream_state)

    def get(self, identity):
        with self.connection() as db:
            row = db.execute('SELECT body FROM tasks WHERE id=?', (identity,)).fetchone()
        if not row:return None
        value=json.loads(row[0])
        if value.get('kind')=='conversation':
            from .conversation_history import upgrade_task
            upgrade_task(value)
        return value

    def all(self):
        with self.connection() as db:
            rows = db.execute('SELECT body FROM tasks').fetchall()
        return sorted((json.loads(row[0]) for row in rows), key=lambda t: t['created_at'], reverse=True)

    def restore(self, rows, mode):
        # Validate every row before opening a write transaction. Never restore an active operation.
        prepared = prepare_restore(rows)
        added = 0
        with self.connection() as db:
            if mode == 'replace':
                db.execute('DELETE FROM tasks')
                from .conversation_history import reset
                reset(db)
                from .stream_journal import forget
                forget(db)
            for row in prepared:
                exists = db.execute('SELECT 1 FROM tasks WHERE id=?', (row['id'],)).fetchone()
                if exists and mode != 'replace':
                    continue
                db.execute('INSERT INTO tasks VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',
                           (row['id'], json.dumps(row, ensure_ascii=False)))
                if row.get('kind') == 'conversation':
                    from .conversation_history import record_task
                    record_task(db,row)
                added += 1
        return added


def event(task, tool, message, **extra):
    from .diagnostics import record
    record('task.state',task_id=task.get('id',''),task_state=task.get('status',''),status='error' if task.get('status')=='failed' else 'ok')
    task['events'].append({'time': stamp(), 'tool': tool, 'message': message, **extra})
    task['events'] = task['events'][-150:]


def task_key(store, identity):
    return (str(store.path.resolve()), identity)


def recovered(store, task):
    if task and task['status']=='created':
        from .agent_start_requests import locks
        if locks.instance().locked():return task
    if task and task['status'] in ('running','created') and task_key(store, task['id']) not in ACTIVE:
        task['status'] = 'interrupted'
        task['phase'] = 'interrupted'
        task['error'] = '运行已中断；可手动继续，程序会复用已保存结果；执行结果不明的操作会要求先核对'
        event(task, 'checkpoint', task['error'])
        store.save(task)
    return task


def available(task):
    tools = ['search_memory', 'request_input']
    if task['sources']:
        tools.append('build_materials')
    if task.get('materials'):
        tools.append('verify_materials')
    if (task.get('verification') or {}).get('passed'):
        tools.append('finish')
    return tools


def validate_materials(task, raw):
    data = Materials.model_validate(raw).model_dump()
    issues = []
    sources = task['sources']
    def check(evidence, label):
        source = sources.get(evidence['source_id'])
        if not source or evidence['quote'] not in source['text']:
            issues.append(f'{label}：引文未出现在指定记忆原文中')
    for i, requirement in enumerate(data['requirements']):
        if requirement['quote'] not in task['input']['jd']:
            issues.append(f'岗位要求 {i + 1}：不是岗位原文中的引文')
        for e in requirement['evidence']:
            check(e, f'匹配依据 {i + 1}')
    sections = {'project': set(LABELS) | {'role'}, 'skill': {'skill'}, 'work': {'experience'}, 'other': {'experience'}, 'honor': {'honor'}}
    for i, point in enumerate(data['resume_points']):
        check(point, f'简历条目 {i + 1}')
        source = sources.get(point['source_id'])
        if source and point['section'] not in sections.get(source['category'], set()):
            issues.append(f'简历条目 {i + 1}：栏目与来源类别不一致')
    if any(not q.strip() or len(q) > 800 for q in data['interview_questions'] + data['gaps']):
        issues.append('问题或缺口文本为空或过长')
    return data, list(dict.fromkeys(issues))


def resume_state(task):
    """Use only literal source excerpts for factual resume fields."""
    state = {'personalInfo': {}, 'education': [], 'projects': [], 'pendingProjects': [],
             'workExperience': [], 'honors': [], 'skills': [], 'summary': '',
             'career': {'direction': task['input']['direction'], 'jd': task['input']['jd']}}
    from .resume_layout import new_resume_defaults
    state = new_resume_defaults(state)
    # Reuse the existing fact mapper; no model-generated personal information.
    from .api.resume import _split_fact, _FACT_KEY_MAP, _norm_key, _dates_of
    for source in task['sources'].values():
        if source['category'] == 'info':
            fact = _split_fact(source['text'])
            if fact:
                key, value = fact
                field = _FACT_KEY_MAP.get(key) or _FACT_KEY_MAP.get(_norm_key(key))
                if field:
                    state['personalInfo'].setdefault(field, value)
                if key in ('学校', '大学', '本科院校'):
                    state['education'].append({'id': len(state['education']) + 1000, 'school': value,
                                               'degree': '', 'major': '', 'startDate': '', 'endDate': ''})
    state['personalInfo']['applicationPosition'] = task['input']['title']
    grouped = {}
    for point in task['materials']['resume_points']:
        grouped.setdefault(point['source_id'], []).append(point)
    for i, (sid, points) in enumerate(grouped.items(), 1):
        source = task['sources'][sid]
        start, end = _dates_of(source.get('event_time', ''))
        quotes = '\n'.join(dict.fromkeys(p['quote'] for p in points))
        if source['category'] == 'project':
            blocks = [{'key': key, 'label': label, 'text': '\n'.join(dict.fromkeys(
                p['quote'] for p in points if p['section'] == key)), 'visible': True, 'locked': False,
                'evidence': [p['quote'] for p in points if p['section'] == key]} for key, label in LABELS.items()]
            project = {'id': i, 'projectName': source['title'], 'role': next((p['quote'] for p in points if p['section'] == 'role'), ''),
                       'startDate': start, 'endDate': end, 'description': quotes, 'briefIntroduction': '',
                       'originalDescription': source['text'], 'sources': [{'id': sid, 'text': source['text'], 'title': source['title']}],
                       'blocks': blocks}
            project['missing'] = project_missing(project)
            project['included'] = not project['missing']
            state['pendingProjects' if project['missing'] else 'projects'].append(project)
        elif source['category'] == 'skill':
            state['skills'].extend({'id': i * 100 + j, 'skillName': p['quote']} for j, p in enumerate(points))
        elif source['category'] == 'work':
            state['workExperience'].append({'id': i, 'company': source['title'], 'position': '', 'startDate': start,
                                             'endDate': end, 'description': quotes})
        elif source['category'] == 'honor':
            state['honors'].append({'id': i, 'honorName': source['title'], 'date': source.get('event_time', ''), 'description': quotes})
        elif source['category'] == 'other':
            section = next((s for s in state['customSections'] if s['id'] == 'memory-other'), None)
            if section is None:
                section = {'id':'memory-other','title':'其他经历素材','visible':True,'items':[]}
                state['customSections'].append(section)
            section['items'].append({'title':source['title'],'date':source.get('event_time',''),'description':quotes})
    return new_resume_defaults(state)


def resume_materials(task):
    """Review every retrieved experience, including ones not used in resume points."""
    from .api.resume import _dates_of
    state = resume_state(task)
    state['projects'].extend(state.pop('pendingProjects', []))
    for source in task['sources'].values():
        category, title = source['category'], source['title']
        start, end = _dates_of(source.get('event_time', ''))
        if category == 'project' and not any(p.get('projectName') == title for p in state['projects']):
            state['projects'].append({'id':len(state['projects'])+1, 'projectName':title,
                'description':source['text'], 'originalDescription':source['text'], 'role':'',
                'startDate':start, 'endDate':end, 'sources':[source]})
        elif category == 'work' and not any(w.get('company') == title for w in state['workExperience']):
            state['workExperience'].append({'id':len(state['workExperience'])+1, 'company':title,
                'position':'', 'description':source['text'], 'startDate':start, 'endDate':end})
        elif category == 'honor' and not any(h.get('honorName') == title for h in state['honors']):
            state['honors'].append({'id':len(state['honors'])+1, 'honorName':title,
                'date':source.get('event_time',''), 'description':source['text']})
        elif category == 'skill' and not any(s.get('skillName') == source['text'] for s in state['skills']):
            state['skills'].append({'id':len(state['skills'])+1,'skillName':source['text']})
        elif category == 'other':
            section = next((s for s in state['customSections'] if s['id']=='memory-other'), None)
            if section is None:
                section={'id':'memory-other','title':'其他经历素材','visible':True,'items':[]}
                state['customSections'].append(section)
            if not any(item['title']==title for item in section['items']):
                section['items'].append({'title':title,'date':source.get('event_time',''),'description':source['text']})
    return state


async def search_memory(task, query):
    if not query.strip():
        raise ValueError('检索词不能为空')
    items = await semantic_memory.read(query, top_k=12)
    # Add profile facts for resume identity, without importing conversation guesses.
    items += await semantic_memory.read_by_category('info', limit=20)
    count = 0
    for item in items:
        if item.category not in ('info', 'project', 'work', 'skill', 'honor', 'other') or not item.text.strip():
            continue
        sid = item.id
        if sid not in task['sources'] and len(task['sources']) >= 40:
            continue
        remaining = 60000 - sum(len(s['text']) for key, s in task['sources'].items() if key != sid)
        if remaining < 100:
            continue
        task['sources'][sid] = {'id': sid, 'title': str(item.metadata.get('title') or item.text[:40])[:100],
                                'text': item.text[:min(6000, remaining)], 'category': item.category, 'event_time': item.event_time or ''}
        count += 1
    task['verification'] = None
    return f'本次检索 {count} 条，累计 {len(task["sources"])} 条可引用材料'


async def build_materials(task):
    payload = {'job': task['input'], 'sources': list(task['sources'].values()),
               'user_answers': task['answers'], 'previous_issues': (task.get('verification') or {}).get('issues', []),
               'schema': Materials.model_json_schema()}
    result = await llm_client.chat([{'role': 'system', 'content': JOB_AGENT_MATERIAL_PROMPT},
                                    {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
                                   temperature=0.1, max_tokens=6500)
    task['materials'] = Materials.model_validate(parse_json(result)).model_dump()
    task['verification'] = None
    return '申请材料草稿已生成，尚待程序核对引文'


async def run(store, identity):
    task = store.get(identity)
    stage = '规划'
    try:
        # Each continuation has a bounded budget; observations survive restart.
        for _ in range(MAX_STEPS):
            if task['status'] != 'running':
                return
            if task['calls'] >= 90:
                task['status'] = 'paused'
                task['error'] = '本任务已达到 90 次规划上限，请整理材料后创建新任务'
                event(task, 'budget', task['error'])
                store.save(task)
                return
            tools = available(task)
            context = {'job': task['input'], 'allowed_tools': tools, 'source_count': len(task['sources']),
                       'source_catalog': [{'id': s['id'], 'title': s['title'], 'category': s['category']} for s in task['sources'].values()],
                       'has_materials': bool(task['materials']), 'verification': task['verification'],
                       'answers': task['answers'], 'recent_observations': task['events'][-10:],
                       'decision_schema': Decision.model_json_schema()}
            task['calls'] += 1
            stage = '规划'
            store.save(task)
            try:
                output = await llm_client.chat([{'role': 'system', 'content': JOB_AGENT_CONTROL_PROMPT},
                                                {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}],
                                               temperature=0.1, max_tokens=900)
                decision = Decision.model_validate(parse_json(output))
                if decision.tool not in tools:
                    raise ValueError('当前步骤不允许使用该工具')
                stage = {'search_memory':'检索记忆', 'build_materials':'生成材料', 'verify_materials':'核对引文',
                         'request_input':'询问用户', 'finish':'交付材料'}[decision.tool]
                event(task, 'tool.start', '正在' + stage, reason=decision.reason)
                store.save(task)
                if decision.tool == 'search_memory':
                    message = await search_memory(task, decision.query)
                elif decision.tool == 'build_materials':
                    message = await build_materials(task)
                elif decision.tool == 'verify_materials':
                    _, issues = validate_materials(task, task['materials'])
                    task['verification'] = {'passed': not issues, 'issues': issues, 'checked_at': stamp()}
                    message = '引文核对通过；匹配判断仍需人工核对' if not issues else '引文核对失败：' + '；'.join(issues[:6])
                elif decision.tool == 'request_input':
                    if not decision.question.strip():
                        raise ValueError('请给出需要用户补充的问题')
                    task['question'] = decision.question
                    task['status'] = 'waiting_input'
                    message = decision.question
                else:
                    state = resume_state(task)
                    task['pending_projects'] = [{'title': p['projectName'], 'missing': p['missing']} for p in state['pendingProjects']]
                    task['status'] = 'completed'
                    task['error'] = ''
                    message = f'材料准备完成；{len(state["pendingProjects"])} 个项目还需补充事实，尚未写入简历或待办'
                event(task, decision.tool, message, reason=decision.reason)
                task['consecutive_errors'] = 0
            except (ValueError, TypeError) as exc:
                # Do not expose source text, credentials or HTTP response bodies in errors.
                task['consecutive_errors'] += 1
                event(task, 'validation', '工具输出或参数无效，请修正后重试', issues=str(exc)[:300] if type(exc) is ValueError else '')
                if task['consecutive_errors'] >= 3:
                    raise RuntimeError('连续三次输出无效，请继续任务重试或补充材料') from None
            store.save(task)
            if task['status'] != 'running':
                return
        task['status'] = 'paused'
        task['error'] = '本轮已达到 18 次规划上限，可检查记录后继续'
        event(task, 'budget', task['error'])
        store.save(task)
    except asyncio.CancelledError:
        # The cancel endpoint persists cancellation before interrupting the model call.
        current = store.get(identity)
        if current and current['status'] == 'running':
            current['status'] = 'interrupted'
            event(current, 'checkpoint', '服务停止，任务已保存，可以继续')
            store.save(current)
        raise
    except Exception as exc:
        import httpx
        task['status'] = 'failed'
        if isinstance(exc, httpx.HTTPStatusError):
            detail = f'模型服务返回 HTTP {exc.response.status_code}，请检查模型设置或服务额度'
        elif isinstance(exc, httpx.TimeoutException):
            detail = '模型请求超时，请检查网络后继续'
        elif isinstance(exc, httpx.RequestError):
            detail = '无法连接模型服务，请检查网络和服务地址'
        else:
            detail = '请检查模型设置、网络或执行记录后继续'
        task['error'] = f'{stage}未完成：{detail}'
        event(task, 'error', task['error'])
        store.save(task)
    finally:
        ACTIVE.pop(task_key(store, identity), None)


def launch(store, task):
    key = task_key(store, task['id'])
    if key in ACTIVE:
        raise ValueError('任务正在执行')
    task['status'] = 'running'
    task['error'] = ''
    task['question'] = ''
    task['consecutive_errors'] = 0
    event(task, 'checkpoint', '开始执行' if not task['events'] else '从检查点继续')
    store.save(task)
    runner = track_task(asyncio.create_task(run(store, task['id'])), '求职 Agent 执行')
    ACTIVE[key] = runner
    runner.add_done_callback(lambda finished: ACTIVE.pop(key, None) if ACTIVE.get(key) is finished else None)


def new_task(payload):
    payload = AgentInput.model_validate(payload)
    if not payload.title.strip() or not payload.jd.strip() or len(payload.jd.strip()) < 20:
        raise ValueError('请填写岗位名称和至少 20 字的岗位要求')
    task = {'id': uuid4().hex, 'input': payload.model_dump(), 'created_at': stamp(), 'updated_at': stamp(),
            'status': 'created', 'sources': {}, 'materials': None, 'verification': None,
            'events': [], 'answers': [], 'calls': 0, 'question': '', 'error': '',
            'resume_id': None, 'todo_ids': [], 'consecutive_errors': 0}
    return task


def create_task(payload):
    store = TaskStore()
    if any(key[0] == str(store.path.resolve()) for key in ACTIVE):
        raise ValueError('当前账号已有 Agent 任务运行，请等待或取消')
    task = new_task(payload)
    launch(store, task)
    return task


def save_resume(task):
    data, issues = validate_materials(task, task['materials'])
    if issues or not (task.get('verification') or {}).get('passed'):
        raise ValueError('请先完成引文核对')
    from .api.resume import _atomic_write_json, _resume_file
    rid = task.get('resume_id') or 'r-agent-' + task['id']
    path = _resume_file(rid)
    # Retrying must never overwrite edits made in the resume workshop.
    if not path.exists():
        _atomic_write_json(path, {'name': (task['input']['title'] + ' · Agent')[:60], 'state': resume_state(task)})
    task['resume_id'] = rid
    event(task, 'save_resume', '已保存独立简历；原有简历保留')
    return rid


def save_todos(task):
    from datetime import datetime, timedelta
    _, issues = validate_materials(task, task['materials'])
    if issues or not (task.get('verification') or {}).get('passed'):
        raise ValueError('请先完成引文核对')
    base = datetime.fromisoformat(task['created_at']).date()
    ids = []
    for index, plan in enumerate(task['materials']['preparation']):
        item = todo_store.create(TodoInput(title=plan['title'].strip(), notes=plan['notes'],
                                         due_at=(base + timedelta(days=plan['day'] - 1)).isoformat()),
                                 source='manual', source_id=f'job-agent:{task["id"]}:{index}')
        ids.append(item.id)
    task['todo_ids'] = ids
    event(task, 'save_todos', f'已保存 {len(ids)} 项准备待办；重复点击不会重复创建')
    return ids

"""Account-local career workspaces; existing agent tasks and resumes remain independent."""
from __future__ import annotations

import copy
import hashlib
import json
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from . import job_agent as jobs, interview_agent as interviews, resume_roles as roles


class JobInput(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    jd: str = Field(default='', max_length=16000)
    direction: Literal['ai-app', 'algorithm'] = 'ai-app'
    goal: str = Field(default='准备岗位简历、匹配分析和一周面试计划', max_length=1000)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def new_job(payload, identity=None):
    value = JobInput.model_validate(payload).model_dump()
    if not value['title'].strip():
        raise ValueError('请填写岗位名称')
    return {'id': identity or uuid4().hex, 'kind': 'career', 'input': value,
            'created_at': jobs.stamp(), 'updated_at': jobs.stamp(), 'status': 'saved',
            'job_ids': [], 'resume_ids': [], 'interview_ids': [], 'selected_resume_id': '',
            'plan_id': '', 'selection': None}


def restore(row):
    result = new_job(row['input'], row['id'])
    for key in ('created_at', 'updated_at'):
        result[key] = row[key]
    for key in ('job_ids', 'resume_ids', 'interview_ids'):
        values = row.get(key, [])
        if not isinstance(values, list) or len(values) > 1000 or any(not isinstance(v, str) or len(v) > 100 for v in values):
            raise ValueError('求职工作台关联数据无效')
        result[key] = list(dict.fromkeys(values))
    selected = row.get('selected_resume_id', '')
    if not isinstance(selected, str) or len(selected) > 100:
        raise ValueError('求职工作台参考版本无效')
    if selected and selected not in result['resume_ids']:
        raise ValueError('求职工作台参考版本无效')
    result['selected_resume_id'] = selected
    # Analysis snapshots are not portable; a restored workspace explicitly reanalyzes.
    return result


def resume_rows():
    from .api.resume import _list_resumes, _read_resume_file, _resume_file
    rows = []
    for row in _list_resumes():
        try:
            state = _read_resume_file(_resume_file(row['id']))['state']
            info = state.get('personalInfo') if isinstance(state.get('personalInfo'), dict) else {}
            career = state.get('career') if isinstance(state.get('career'), dict) else {}
            rows.append({**row, 'career': career, 'position': info.get('applicationPosition', '')})
        except Exception:
            rows.append({**row, 'career': {}, 'position': '', 'unreadable': True})
    return rows


def sync():
    """Import by explicit origin IDs or an exact title/JD pair, never title alone."""
    store = jobs.TaskStore()
    records = store.all()
    workspaces = [r for r in records if r.get('kind') == 'career']
    by_id = {r['id']: r for r in records}
    known_jobs = {i: w for w in workspaces for i in w['job_ids']}
    known_interviews = {i: w for w in workspaces for i in w['interview_ids']}
    known_resumes = {i: w for w in workspaces for i in w['resume_ids']}
    changed = {}

    def destination(row, prefix):
        identity = hashlib.sha256((prefix + row['id']).encode()).hexdigest()[:32]
        existing = next((w for w in workspaces if w['id'] == identity), None)
        if existing:
            return existing
        payload = {k: v for k, v in row['input'].items() if k in JobInput.model_fields}
        workspace = new_job(payload, identity)
        workspace['created_at'] = row['created_at']
        workspaces.append(workspace)
        changed[identity] = workspace
        return workspace

    for row in records:
        if row.get('kind') is not None or row['id'] in known_jobs:
            continue
        workspace = destination(row, 'job:')
        workspace['job_ids'].append(row['id']); known_jobs[row['id']] = workspace
        if row.get('resume_id') and row['resume_id'] not in known_resumes:
            workspace['resume_ids'].append(row['resume_id']); known_resumes[row['resume_id']] = workspace
        changed[workspace['id']] = workspace
    # Parent retries can occur in either timestamp order; resolve the parent chain.
    def interview_destination(row, seen=None):
        seen = seen or set()
        if row['id'] in seen:
            return None
        seen.add(row['id'])
        if row['id'] in known_interviews:
            return known_interviews[row['id']]
        if row.get('job_task_id') in known_jobs:
            return known_jobs[row['job_task_id']]
        parent = by_id.get(row.get('practice_origin', {}).get('task_id'))
        if parent and parent.get('kind') == 'interview':
            return interview_destination(parent, seen)
        matches = [w for w in workspaces if w['input']['title'] == row['input']['title'] and
                   w['input']['jd'] and w['input']['jd'] == row['input']['jd']]
        return matches[0] if len(matches) == 1 else None

    for row in sorted(records, key=lambda r: r['created_at']):
        if row.get('kind') != 'interview' or row['id'] in known_interviews:
            continue
        workspace = interview_destination(row) or destination(row, 'interview:')
        workspace['interview_ids'].append(row['id']); known_interviews[row['id']] = workspace
        rid = row.get('selected_resume_id')
        if rid and rid not in known_resumes:
            workspace['resume_ids'].append(rid); known_resumes[rid] = workspace
        changed[workspace['id']] = workspace
    for row in resume_rows():
        if row['id'] in known_resumes:
            continue
        career = row['career']
        matches = [w for w in workspaces if w['input']['title'] == (career.get('roleTitle') or row['position']) and
                   career.get('jd') and w['input']['jd'] == career['jd']]
        explicit = all(isinstance(career.get(key), str) and 0 < len(career[key].strip()) <= limit
                       for key, limit in [('roleTitle', 100), ('jd', 16000), ('rolePlanId', 100)])
        if not matches and explicit:
            # A confirmed role-plan result from chat/Skill is an explicit job origin.
            identity = hashlib.sha256(('resume:' + career['rolePlanId']).encode()).hexdigest()[:32]
            workspace = next((w for w in workspaces if w['id'] == identity), None)
            if workspace is None:
                workspace = new_job({'title': career['roleTitle'], 'jd': career['jd'],
                                     'direction': 'algorithm' if career.get('direction') == 'algorithm' else 'ai-app'}, identity)
                workspaces.append(workspace)
            matches = [workspace]
        if len(matches) == 1:
            workspace = matches[0]
            workspace['resume_ids'].append(row['id']); known_resumes[row['id']] = workspace
            changed[workspace['id']] = workspace
    for workspace in changed.values():
        store.save(workspace)
    return len(changed)


def get(identity):
    row = jobs.TaskStore().get(identity)
    if not row or row.get('kind') != 'career':
        raise ValueError('岗位不存在，请检查当前账号')
    return row


def linked_task(workspace, identity, kind):
    key = 'job_ids' if kind is None else 'interview_ids'
    row = jobs.TaskStore().get(identity)
    if identity not in workspace[key] or not row or row.get('kind') != kind:
        raise ValueError('记录不属于当前岗位')
    return jobs.recovered(jobs.TaskStore(), row)


def resume_document(workspace, identity):
    from .api.resume import _resume_file, _read_resume_file
    if identity not in workspace['resume_ids'] or not _resume_file(identity).is_file():
        raise ValueError('简历版本不属于当前岗位或已删除')
    return _read_resume_file(_resume_file(identity))


def plans(workspace):
    result = []
    for identity in workspace['job_ids']:
        row = jobs.TaskStore().get(identity)
        if row and (row.get('verification') or {}).get('passed') and row.get('materials'):
            result.append({'kind': 'job', 'id': identity, 'title': '岗位准备计划',
                           'items': row['materials']['preparation'], 'saved': bool(row.get('todo_ids'))})
    for identity in workspace['interview_ids']:
        row = jobs.TaskStore().get(identity)
        if row and row.get('kind') == 'interview' and row['status'] == 'completed':
            result.append({'kind': 'interview', 'id': identity, 'title': '面试练习计划',
                           'items': interviews.report(row)['practice'], 'saved': bool(row.get('todo_ids'))})
    return result


def detail(identity):
    workspace = get(identity)
    store = jobs.TaskStore()
    resumes = {r['id']: r for r in resume_rows()}
    row = copy.deepcopy(workspace)
    row['resumes'] = sorted([resumes[i] for i in row['resume_ids'] if i in resumes], key=lambda r: r['updated_at'], reverse=True)
    row['jobs'] = [jobs.recovered(store, t) for i in row['job_ids'] if (t := store.get(i)) and t.get('kind') is None]
    row['interviews'] = [jobs.recovered(store, t) for i in row['interview_ids'] if (t := store.get(i)) and t.get('kind') == 'interview']
    row['plans'] = plans(workspace)
    row['plan'] = None
    if workspace['plan_id']:
        try:
            row['plan'] = roles.public_plan(roles.load_plan(workspace['plan_id']))
        except ValueError:
            pass
    return row


def attach(identity, key, target):
    workspace = get(identity)
    if target not in workspace[key]:
        workspace[key].append(target)
    jobs.TaskStore().save(workspace)
    return workspace


def editable_fields(state):
    """Address stable text fields only, never arbitrary JSON paths or factual identity fields."""
    fields = []
    def add(path, label, value):
        if isinstance(value, str) and value.strip():
            fields.append({'path': path, 'label': label[:200], 'before': value})
    add(['summary'], '个人简介', state.get('summary'))
    for section, label, name in [('workExperience', '工作经历', 'company'), ('honors', '荣誉', 'honorName')]:
        for index, item in enumerate(state.get(section, [])):
            add([section, index, 'description'], label + ' · ' + str(item.get(name, '')), item.get('description'))
    for index, section in enumerate(state.get('customSections', [])):
        for number, item in enumerate(section.get('items', [])):
            add(['customSections', index, 'items', number, 'description'], str(section.get('title', '')) + ' · ' + str(item.get('title', '')), item.get('description'))
    for index, item in enumerate(state.get('projects', [])):
        add(['projects', index, 'description'], str(item.get('projectName', '项目')), item.get('description'))
        blocks = item.get('blocks', {})
        if isinstance(blocks, dict):
            for key, value in blocks.items():
                if isinstance(value, dict):
                    add(['projects', index, 'blocks', key, 'text'], str(item.get('projectName', '项目')) + ' · ' + key, value.get('text'))
        elif isinstance(blocks, list):
            for number, value in enumerate(blocks):
                if isinstance(value, dict):
                    add(['projects', index, 'blocks', number, 'text'], str(item.get('projectName', '项目')) + ' · ' + str(value.get('key', '')), value.get('text'))
    return fields[:300]


def feedback(identity, interview_id, resume_id):
    workspace = get(identity)
    task = linked_task(workspace, interview_id, 'interview')
    if task['status'] != 'completed':
        raise ValueError('请先完成面试并生成总结')
    document = resume_document(workspace, resume_id)
    report = interviews.report(task)
    return {'resume_id': resume_id, 'interview_id': interview_id, 'revision': digest(document),
            'fields': editable_fields(document['state']), 'gaps': report['gaps'],
            'note': '请根据反馈修改真实经历的表达；面试回答与示范答案不会自动转为履历事实。'}


class TextEdit(BaseModel):
    path: list[str | int] = Field(min_length=1, max_length=6)
    before: str = Field(max_length=20000)
    after: str = Field(max_length=20000)


class FeedbackInput(BaseModel):
    resume_id: str = Field(max_length=100)
    interview_id: str = Field(max_length=100)
    revision: str = Field(pattern='^[a-f0-9]{64}$')
    confirmed: bool = False
    edits: list[TextEdit] = Field(min_length=1, max_length=100)


def apply_feedback(identity, payload):
    from .api.resume import _atomic_write_json, _resume_file, _validate_resume_payload
    workspace = get(identity)
    preview = feedback(identity, payload.interview_id, payload.resume_id)
    if not payload.confirmed:
        raise ValueError('请确认修改均为真实经历后再保存')
    if payload.revision != preview['revision']:
        raise ValueError('源简历已修改，请重新加载建议再保存')
    document = resume_document(workspace, payload.resume_id)
    state = copy.deepcopy(document['state'])
    allowed = {json.dumps(f['path']): f['before'] for f in preview['fields']}
    seen = set()
    changed = False
    for edit in payload.edits:
        key = json.dumps(edit.path)
        if key in seen or key not in allowed or edit.before != allowed[key]:
            raise ValueError('修改字段已变化或不属于当前简历')
        seen.add(key)
        parent = state
        for part in edit.path[:-1]:
            parent = parent[part]
        parent[edit.path[-1]] = edit.after
        changed |= edit.after != edit.before
    if not changed:
        raise ValueError('请先修改至少一处简历表达')
    _validate_resume_payload(state)
    state.setdefault('career', {})['feedbackOrigin'] = {'resume_id': payload.resume_id, 'interview_id': payload.interview_id}
    rid = 'r-feedback-' + digest({'job': identity, **payload.model_dump()})[:24]
    if not _resume_file(rid).exists():
        _atomic_write_json(_resume_file(rid), {'name': (document['name'] + ' · 面试改进版')[:60], 'state': state})
    attach(identity, 'resume_ids', rid)
    return {'resume_id': rid, 'view': 'resume'}

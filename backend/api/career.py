"""Unified career navigation and explicit job/version associations."""
import copy

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import career, job_agent as jobs, interview_agent as interviews, resume_roles as roles
from ..config import config

router = APIRouter(prefix='/career')


def required(identity):
    try:
        return career.get(identity)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None


def model_ready():
    cfg = config.get_llm_cfg()
    if not cfg.get('base_url') or not cfg.get('api_key'):
        raise HTTPException(400, '请先在设置中配置文字模型')


@router.get('/capabilities')
async def capabilities():
    return {'version': 1, 'workspace': True, 'shared_selection': True, 'feedback_versions': True}


@router.post('/sync')
async def sync():
    return {'imported': career.sync()}


@router.get('/jobs')
async def list_jobs():
    rows = [r for r in jobs.TaskStore().all() if r.get('kind') == 'career']
    resumes = career.resume_rows()
    live = {r['id'] for r in resumes}
    rows = [{**r, 'resume_count': len(set(r['resume_ids']) & live)} for r in rows]
    linked = {rid for row in rows for rid in row['resume_ids']}
    return {'jobs': rows, 'unlinked_resumes': [r for r in resumes if r['id'] not in linked]}


@router.post('/jobs', status_code=201)
async def create(payload: career.JobInput):
    try:
        row = career.new_job(payload.model_dump()); jobs.TaskStore().save(row)
        return row
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get('/jobs/{identity}')
async def detail(identity: str):
    required(identity)
    return career.detail(identity)


@router.put('/jobs/{identity}')
async def update(identity: str, payload: career.JobInput):
    row = required(identity)
    if not payload.title.strip():
        raise HTTPException(422, '请填写岗位名称')
    if row['input'] != payload.model_dump():
        row.update(input=payload.model_dump(), plan_id='', selection=None)
    jobs.TaskStore().save(row)
    return row


class AnalyzeInput(BaseModel):
    research: bool = False
    resume_id: str = Field(default='', max_length=100)


@router.post('/jobs/{identity}/analyze')
async def analyze(identity: str, payload: AnalyzeInput):
    row = required(identity); model_ready()
    signature = career.digest(row['input'])
    draft = None
    base = None
    try:
        if payload.resume_id:
            draft = career.resume_document(row, payload.resume_id)['state']
        for task_id in reversed(row['job_ids']):
            task = career.linked_task(row, task_id, None)
            if task['status'] == 'completed' and (task.get('verification') or {}).get('passed') and task['input']['jd'] == row['input']['jd']:
                base = jobs.resume_materials(task); break
        plan = await roles.create_plan(roles.PlanInput(**{k: v for k, v in row['input'].items() if k != 'goal'},
                                                     research=payload.research, draft=draft), base=base)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    fresh = required(identity)
    if career.digest(fresh['input']) != signature:
        raise HTTPException(409, '岗位要求已修改，请重新分析')
    fresh.update(plan_id=plan['id'], selection=None)
    jobs.TaskStore().save(fresh)
    return plan


@router.post('/jobs/{identity}/resume')
async def generate(identity: str, payload: roles.SelectionInput):
    row = required(identity)
    if not row['plan_id']:
        raise HTTPException(409, '请先分析岗位与素材')
    plan_id = row['plan_id']
    try:
        result = await roles.save_plan(plan_id, payload)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    fresh = required(identity)
    if fresh['plan_id'] != plan_id:
        raise HTTPException(409, '岗位分析已更新，已保存的简历可在历史版本中关联')
    fresh['selection'] = payload.model_dump()
    if result['resume_id'] not in fresh['resume_ids']:
        fresh['resume_ids'].append(result['resume_id'])
    fresh['selected_resume_id'] = result['resume_id']
    plan = roles.load_plan(plan_id)
    if plan['research']:
        fresh['input']['jd'] = plan['jd']
    jobs.TaskStore().save(fresh)
    return {'resume_id': result['resume_id'], 'view': 'resume'}


class LinkInput(BaseModel):
    resume_id: str = Field(min_length=1, max_length=100)


@router.post('/jobs/{identity}/blank-resume')
async def blank_resume(identity: str):
    from .resume import _atomic_write_json, _resume_file
    from ..resume_layout import new_resume_defaults
    row = required(identity)
    rid = 'r-blank-' + jobs.uuid4().hex[:16]
    state = new_resume_defaults({'personalInfo': {'applicationPosition': row['input']['title']},
                                 **{key: [] for key in roles.FIELDS}}, row['input']['direction'], row['input']['jd'])
    _atomic_write_json(_resume_file(rid), {'name': (row['input']['title'] + ' · 空白版')[:60], 'state': state})
    career.attach(identity, 'resume_ids', rid)
    return {'resume_id': rid, 'view': 'resume'}


class ReferenceInput(BaseModel):
    resume_id: str = Field(default='', max_length=100)


@router.post('/jobs/{identity}/reference')
async def reference(identity: str, payload: ReferenceInput):
    row = required(identity)
    if payload.resume_id:
        try:
            career.resume_document(row, payload.resume_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    row['selected_resume_id'] = payload.resume_id
    jobs.TaskStore().save(row)
    return row


@router.post('/jobs/{identity}/link-resume')
async def link_resume(identity: str, payload: LinkInput):
    row = required(identity)
    if not any(r['id'] == payload.resume_id and not r.get('unreadable') for r in career.resume_rows()):
        raise HTTPException(404, '简历不存在或无法读取')
    if payload.resume_id not in row['resume_ids']:
        row['resume_ids'].append(payload.resume_id)
    row['selected_resume_id'] = payload.resume_id
    jobs.TaskStore().save(row)
    return row


@router.post('/jobs/{identity}/clone-resume')
async def clone_resume(identity: str, payload: LinkInput):
    from .resume import _atomic_write_json, _resume_file
    row = required(identity)
    try:
        document = copy.deepcopy(career.resume_document(row, payload.resume_id))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    rid = 'r-version-' + jobs.uuid4().hex[:16]
    document['name'] = (document['name'] + ' · 新版本')[:60]
    _atomic_write_json(_resume_file(rid), document)
    career.attach(identity, 'resume_ids', rid)
    return {'resume_id': rid, 'view': 'resume'}


@router.post('/jobs/{identity}/prepare', status_code=202)
async def prepare(identity: str):
    row = required(identity); model_ready()
    try:
        task = jobs.create_task(jobs.AgentInput.model_validate(row['input']))
    except ValueError as exc:
        raise HTTPException(422, '请补充至少20字岗位职责；同时只能执行一个Agent') from None
    career.attach(identity, 'job_ids', task['id'])
    return task


class InterviewInput(BaseModel):
    rounds: int = Field(default=5, ge=3, le=12)
    resume_id: str = Field(default='', max_length=100)


@router.post('/jobs/{identity}/interview', status_code=202)
async def interview(identity: str, payload: InterviewInput):
    row = required(identity); model_ready()
    try:
        if payload.resume_id:
            career.resume_document(row, payload.resume_id)
        parent = ''
        for task_id in reversed(row['job_ids']):
            task = career.linked_task(row, task_id, None)
            if task['status'] == 'completed' and all(task['input'][key] == row['input'][key] for key in ('title', 'jd', 'direction')):
                parent = task_id; break
        task = interviews.create({**row['input'], 'rounds': payload.rounds}, parent, payload.resume_id)
    except ValueError:
        raise HTTPException(422, '请补充至少20字岗位要求，检查参考简历，并等待当前Agent结束') from None
    career.attach(identity, 'interview_ids', task['id'])
    return task


@router.get('/jobs/{identity}/feedback/{interview_id}/{resume_id}')
async def feedback(identity: str, interview_id: str, resume_id: str):
    required(identity)
    try:
        return career.feedback(identity, interview_id, resume_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post('/jobs/{identity}/feedback')
async def apply_feedback(identity: str, payload: career.FeedbackInput):
    required(identity)
    try:
        return career.apply_feedback(identity, payload)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None

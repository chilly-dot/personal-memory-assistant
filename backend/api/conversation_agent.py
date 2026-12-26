import asyncio
from copy import deepcopy
import json
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .. import conversation_agent as agent, agent_store as jobs, skills
from ..config import config
from .. import server_mode

router=APIRouter(prefix='/conversation-agent')


class ContinueInput(BaseModel):
    answer: str=Field(default='',max_length=16000)


class ApprovalInput(BaseModel):
    approve: bool
    draft: dict | None=None
    arguments: dict | None=None


from ..agent_feedback import FeedbackInput,SampleInput

@router.post('/tasks/{identity}/feedback',status_code=201)
async def feedback_create(identity:str,payload:FeedbackInput):
    get_task(identity)
    from .. import agent_feedback
    return await asyncio.to_thread(agent_feedback.create,identity,payload)

@router.post('/tasks/{identity}/feedback/{fid}/sample')
async def feedback_sample(identity:str,fid:str,payload:SampleInput):
    get_task(identity)
    from .. import agent_feedback
    try:return await asyncio.to_thread(agent_feedback.review,fid,identity,payload)
    except ValueError as exc:raise HTTPException(422,str(exc)) from None

@router.get('/tasks/{identity}/feedback/{fid}/sample')
async def feedback_export(identity:str,fid:str):
    get_task(identity)
    from .. import agent_feedback
    try:row=await asyncio.to_thread(agent_feedback.get,fid,identity)
    except ValueError:raise HTTPException(404,'反馈不存在') from None
    if not row['sample']:raise HTTPException(409,'尚未保存经确认的测试样例')
    return Response(json.dumps(row['sample'],ensure_ascii=False,indent=2),media_type='application/json',headers={'Content-Disposition':'attachment; filename="feedback-sample.json"','Cache-Control':'no-store'})


def get_task(identity):
    store=jobs.TaskStore(); task=store.get(identity)
    if not task or task.get('kind')!='conversation':
        raise HTTPException(404,'对话任务不存在')
    server_mode.task_access(task)
    return store,jobs.recovered(store,task)


def launch(store,task,approved=None):
    try:
        agent.launch(store,task,approved)
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from None


@router.get('/capabilities')
async def capabilities():
    return {'version':11,'streaming':True,'reasoning_stream':True,'stream_protocol':2,'start_receipts':1,'strategy':'react','native_tools':True,'automatic':True,'role_selection':True,'skills':True,
            'file_resources':True,'delivery_acceptance':True,'located_citations':True,
            'task_checklist':True,'document_retry_receipts':True,'fact_consistency':True,
            'automatic_workflow':True,'web_search':True,'knowledge_search':True,'document_outputs':True,
            'todo_field_errors':True,'todo_repair_draft':True,'todo_idempotency':True,
            'directory':'' if server_mode.enabled() else str(skills.root()),
            'tools':[t['name'] for t in agent.TOOLS.catalog() if server_mode.visible_tool(t['name'])],
            'permissions':['automatic','approval'],'content_confirmation':'sensitive_only','step_limit':agent.agent_safety.limits()['max_steps'],
            'execution_timeout':agent.agent_safety.limits()['timeout_seconds'],'auto_semantic':True}


@router.get('/tools')
async def tools():
    return {'tools':[{**t, 'automatic':t['permission'] in ('read','memory') or t['name'] in agent.agent_policy.AUTOMATIC}
                    for t in agent.TOOLS.catalog() if server_mode.visible_tool(t['name'])], 'directories':agent.general_tools.grants(),
            'permission_levels':{'read':'只读，自动执行','confirm':'修改或生成，逐次确认','execute':'执行代码，逐次确认','memory':'有来源的长期记忆，自动保存'}}


class DirectoryInput(BaseModel):
    allowed_directories: list[str] = Field(default_factory=list,max_length=30)


@router.post('/tool-directories')
async def tool_directories(payload:DirectoryInput):
    try:
        return await asyncio.to_thread(agent.general_tools.save_grants,payload.allowed_directories)
    except (ValueError,OSError) as exc:
        raise HTTPException(422,str(exc)) from None


class StartInput(agent.AgentInput):
    request_id:str|None=Field(default=None,min_length=16,max_length=80,pattern=r'^[a-zA-Z0-9_-]+$')

@router.get('/requests/{request_id}')
async def start_receipt(request_id:str):
    from ..agent_start_requests import lookup,locks
    async with locks.instance():task=lookup(jobs.TaskStore(),request_id)
    if not task:raise HTTPException(404,'尚未找到该启动记录；不代表仍在传输的原请求一定没有成功')
    server_mode.task_access(task)
    return task

@router.post('/tasks',status_code=202)
async def create(payload:StartInput):
    from ..agent_start_requests import locks,digest,lookup
    request_id=getattr(payload,'request_id',None)
    clean=agent.AgentInput.model_validate(payload.model_dump(exclude={'request_id'}))
    async with locks.instance():
        if request_id:
            existing=lookup(jobs.TaskStore(),request_id,digest(clean.model_dump(mode='json')))
            if existing:
                server_mode.task_access(existing)
                return existing
        return await _create(clean,request_id)

async def _create(payload,request_id=None):
    cfg=config.get_llm_cfg()
    if not cfg.get('base_url') or not cfg.get('api_key'):
        from .. import chat_records
        if not chat_records.can_local(payload.model_dump()):
            raise HTTPException(400,'请先在设置中配置文字模型')
    try:
        if request_id:
            from ..agent_start_requests import digest
            return await agent.create(payload,request_id=request_id,request_hash=digest(payload.model_dump(mode='json')))
        return await agent.create(payload)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None


@router.get('/tasks')
async def list_tasks():
    store=jobs.TaskStore()
    rows=[jobs.recovered(store,t) for t in store.all() if t.get('kind')=='conversation']
    visible = []
    for row in rows:
        try:
            server_mode.task_access(row)
            visible.append(row)
        except HTTPException:
            pass
    rows = visible
    return {'tasks':[{k:t[k] for k in ('id','input','status','created_at','updated_at','reply','error')} for t in rows]}


@router.post('/tasks/{identity}/undo-record')
async def undo_record(identity:str):
    from .. import chat_records
    store,task=get_task(identity)
    if task['status']!='completed' or not task.get('chat_record',{}).get('undoable'):
        raise HTTPException(409,'这次对话没有可撤销的记录')
    result=await asyncio.to_thread(chat_records.undo,identity)
    task['chat_record']['undone']=True
    store.save(task)
    return result


@router.get('/tasks/{identity}')
async def detail(identity:str):
    task=get_task(identity)[1]
    if (task['status']=='completed' or task.get('task_plan')) and (task.get('delivery_requirements') or task.get('delivery_errors') or task.get('task_plan')):
        from .. import task_acceptance
        task['acceptance']={**await asyncio.to_thread(task_acceptance.evaluate,task,answering=task['status']=='completed'),
                            'outcome':(task.get('acceptance') or {}).get('outcome','answered')}
    if task.get('ppt_id') and task['status']=='running':
        from .ppt import status
        task['tool_progress']=await status(task['ppt_id'])
    return task


@router.get('/tasks/{identity}/stream')
async def task_stream(identity:str,request:__import__('fastapi').Request,cursor:str='',protocol:int=1):
    from fastapi.responses import StreamingResponse
    from .. import stream_journal,accounts
    from ..runtime_paths import account_id
    import time
    store,task=get_task(identity)
    # Also reconciles a recovered/interrupted task after a process restart.
    with store.connection() as db:state=stream_journal.record_task(db,store,task)
    stream_journal.publish(store,identity,state)
    async def events():
        position=cursor if protocol==2 else '';last_check=0
        wake=stream_journal.signal(store,identity)
        try:
            while not await request.is_disconnected():
                owner=accounts.authenticated(request.cookies.get(accounts.COOKIE))
                if not owner or owner['id']!=account_id.get():return
                wake.clear()
                frames,current=stream_journal.replay(store,identity,position)
                if not current:return
                if frames:
                    if protocol!=2:frames=[current]
                    for frame in frames:
                        position=frame['epoch']+':'+str(frame['seq'])
                        yield 'id: '+position+'\ndata: '+json.dumps(frame,ensure_ascii=False)+'\n\n'
                if current.get('final'):return
                # Task commits wake observers. A slow fallback also detects externally restored data.
                if time.monotonic()-last_check>5:
                    _,latest=get_task(identity)
                    with store.connection() as db:updated=stream_journal.record_task(db,store,latest)
                    stream_journal.publish(store,identity,updated);last_check=time.monotonic()
                try:await asyncio.wait_for(wake.wait(),timeout=1)
                except asyncio.TimeoutError:yield ': keepalive\n\n'
        finally:stream_journal.release(store,identity,wake)
    return StreamingResponse(events(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})


@router.get('/tasks/{identity}/citations/{citation_id}')
async def citation_detail(identity: str, citation_id: str):
    task=get_task(identity)[1]
    from .. import document_evidence
    try:
        return await asyncio.to_thread(document_evidence.detail,task,citation_id)
    except (ValueError,OSError) as exc:
        raise HTTPException(404,str(exc)) from None


@router.post('/tasks/{identity}/approve',status_code=202)
async def approve(identity:str,payload:ApprovalInput):
    store,task=get_task(identity)
    if task['status']!='waiting_approval' or not task.get('pending'):
        raise HTTPException(409,'当前没有等待批准的操作，请刷新记录')
    if any(key[0]==str(store.path.resolve()) for key in jobs.ACTIVE):
        raise HTTPException(409,'当前账号已有 Agent 正在执行')
    if payload.approve and task['pending']['tool'] in ('commit_resume','generate_ppt'):
        from ..plugins import agent_plugins
        if ('career' if task['pending']['tool']=='commit_resume' else 'ppt') not in agent_plugins():
            raise HTTPException(403,'请先启用相应插件并授予 AI 调用权限')
    if task['pending'].get('category_proposal'):
        if payload.arguments is not None or payload.draft is not None:
            raise HTTPException(422, '分类确认不接受修改记忆内容，请先同意或拒绝')
        if not payload.approve:
            pending = deepcopy(task['pending'])
            declined = pending.pop('category_proposal')['name']
            task.setdefault('declined_categories', []).append(declined.casefold())
            pending['arguments']['category'] = 'other'
            jobs.event(task, 'approval', '用户拒绝新建分类，继续将记忆保存到未分类')
            launch(store, task, pending)
            return task
    if not payload.approve:
        jobs.event(task,'approval','用户拒绝本次操作，未执行')
        task['observations'].append({'tool':task['pending']['tool'],'result':{'rejected':True}})
        agent.close_tool_call(task,{'rejected':True,'message':'用户拒绝，禁止执行本次操作'})
        if task['pending'].get('recovery'):task.pop('active_operation',None)
        task.update(status='paused',pending=None,error='操作已拒绝，可补充要求后继续')
        store.save(task); return task
    pending=deepcopy(task['pending'])
    if pending['tool'] in ('create_todo','create_todos') or payload.arguments is not None:
        if pending['tool'] not in ('create_todo','create_todos'):
            raise HTTPException(422,'本次操作不接受待办参数修改')
        try:
            pending['arguments']=agent.TOOLS.validate(pending['tool'],
                payload.arguments if payload.arguments is not None else pending['arguments'])
        except ValueError as exc:
            issue=agent.validation_feedback(exc,pending['tool'])
            message='；'.join(f"{e['field']}：{e['hint']}" for e in issue['errors'])
            raise HTTPException(422, '待办尚未创建。'+message) from None
    if payload.draft is not None:
        if pending['tool']=='commit_resume':
            if task.get('draft', {}).get('kind') == 'resume_selection':
                from ..resume_roles import SelectionInput, load_plan
                try:
                    selection = SelectionInput.model_validate(payload.draft)
                    plan = load_plan(task['draft']['plan']['id'])
                    valid = {row['id'] for row in plan['candidates']}
                    if len(set(selection.selected_ids)) != len(selection.selected_ids) or not set(selection.selected_ids) <= valid:
                        raise ValueError('素材编号无效')
                    if plan['research'] and not selection.confirmed_research:
                        raise ValueError('请先核对调查的岗位要求与来源')
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from None
                task['draft']['selection'] = selection.model_dump()
                jobs.event(task,'approval','用户确认岗位素材取舍，生成独立简历')
                launch(store,task,pending)
                return task
            from .resume import _validate_resume_payload
            state=payload.draft.get('state')
            if not isinstance(state,dict):
                raise HTTPException(422,'简历草稿格式无效')
            if not isinstance(state.get('personalInfo',{}),dict):
                raise HTTPException(422,'简历个人信息格式无效')
            _validate_resume_payload(state)
            task['draft']['state']=state
        elif pending['tool']=='generate_ppt':
            from ..pptgen.spec import Outline
            try:
                task['draft']['outline']=Outline.model_validate(payload.draft['outline']).model_dump()
            except (ValueError,KeyError):
                raise HTTPException(422,'PPT大纲格式无效') from None
        else:
            raise HTTPException(422,'本次操作不接受草稿修改')
    task['pending']=pending
    task.pop('todo_repair',None)
    jobs.event(task,'approval','用户批准本次操作：'+pending['tool'])
    if pending['tool']=='commit_resume' and task.get('draft',{}).get('kind')=='resume_selection':
        raise HTTPException(422,'请勾选并确认岗位素材后生成')
    launch(store,task,pending)
    return task


@router.post('/tasks/{identity}/continue',status_code=202)
async def continue_task(identity:str,payload:ContinueInput):
    store,task=get_task(identity)
    if task.get('budget_locked') and not task.get('ai_budget'):
        raise HTTPException(409,'此流程任务的原预算无法核对，请重新预览创建新执行，不会重置原额度')
    if task['status'] not in ('waiting_input','failed','paused','interrupted'):
        raise HTTPException(409,'当前任务无法继续')
    if any(key[0]==str(store.path.resolve()) for key in jobs.ACTIVE):
        raise HTTPException(409,'当前账号已有 Agent 正在执行')
    if task['status']=='waiting_input' and not payload.answer.strip():
        raise HTTPException(422,'请先回答 Agent 的问题')
    if task['input']['skill'] and (not task.get('skill_info') or not agent.snapshot_dir(task).is_dir()):
        try:
            task['skill_info']=skills.snapshot(task['input']['skill'],agent.snapshot_dir(task))
        except ValueError:
            raise HTTPException(422,'所选技能已删除或停用，请导入/启用后再继续') from None
    if payload.answer.strip():
        task['messages'].append({'role':'user','content':payload.answer.strip()})
        task['answers'].append({'question':task['question'],'answer':payload.answer.strip()})
        await agent.remember_message(task,'user',payload.answer.strip())
    # A failed approved operation is never silently replayed after restart.
    task['pending']=None
    agent.agent_safety.reset(task)
    task.pop('retry_failures',None);task.pop('retry_pause',None)
    task.pop('image_read_failures',None)
    if not task.get('budget_locked'):
        task.pop('ai_budget', None)  # Routine continuations keep their original shared cap.
    launch(store,task)
    return task


@router.post('/tasks/{identity}/cancel')
async def cancel(identity:str):
    store,task=get_task(identity)
    if task['status'] in ('completed','cancelled'):
        return task
    task['status']='cancelled'; jobs.event(task,'cancel','用户取消，已完成的输出保留')
    store.save(task)
    runner=jobs.ACTIVE.get(jobs.task_key(store,identity))
    if runner:
        runner.cancel()
        try:
            await runner
        except asyncio.CancelledError:
            pass
    return task


@router.get('/tasks/{identity}/download')
async def download(identity:str):
    task=get_task(identity)[1]
    return Response(json.dumps(task,ensure_ascii=False,indent=2),media_type='application/json',
                    headers={'Content-Disposition':f'attachment; filename="conversation-agent-{identity}.json"'})


@router.get('/tasks/{identity}/files/{name}')
async def file(identity:str,name:str):
    task=get_task(identity)[1]
    if name not in task['files'] or not re.fullmatch(r'resume\.(docx|pdf)',name):
        raise HTTPException(404,'文件不存在')
    path=agent.artifact_dir(task)/name
    if not path.is_file():
        raise HTTPException(404,'文件已删除或来自未恢复的备份，请重新生成')
    return FileResponse(path,filename=name)


@router.get('/tasks/{identity}/outputs/{path:path}')
async def output(identity:str,path:str):
    task=get_task(identity)[1]
    if path not in task.get('script_files',[]):
        raise HTTPException(404,'脚本输出不存在')
    try:
        file=skills.safe_path(agent.artifact_dir(task)/'workspace',path)
    except ValueError:
        raise HTTPException(404,'脚本输出路径无效') from None
    if not file.is_file():
        raise HTTPException(404,'脚本输出已删除')
    return FileResponse(file,filename=file.name,headers={'X-Content-Type-Options':'nosniff'},media_type='application/octet-stream')


@router.get('/tasks/{identity}/skill-file')
async def skill_file(identity:str,path:str):
    task=get_task(identity)[1]
    if path not in (task.get('skill_info') or {}).get('files',[]):
        raise HTTPException(404,'任务技能文件不存在')
    try:
        file=skills.safe_path(agent.snapshot_dir(task),path)
    except ValueError:
        raise HTTPException(404,'技能文件路径无效') from None
    if not file.is_file():
        raise HTTPException(404,'技能快照已删除')
    return FileResponse(file,filename=file.name,media_type='application/octet-stream',
                        headers={'X-Content-Type-Options':'nosniff'})


@router.get('/tasks/{identity}/discovered-files/{token}')
async def discovered_file(identity: str, token: str):
    task = get_task(identity)[1]
    server_mode.local_only()
    entry = task.get('discovered_files', {}).get(token)
    if not entry:
        raise HTTPException(404, '文件未在此对话中找到，请重新查找')
    try:
        path = agent.general_tools.safe_path(entry['path'], task)
        if str(path) != entry['path'] or not path.is_file():
            raise ValueError('文件已删除或位置发生变化')
        state = path.stat()
        if state.st_size != entry['size'] or state.st_mtime_ns != entry['mtime_ns']:
            raise HTTPException(409, '文件已变更，请重新查找后下载')
    except (OSError, ValueError):
        raise HTTPException(404, '文件不可用或目录授权已撤销，请重新查找') from None
    return FileResponse(path, filename=path.name, media_type='application/octet-stream',
                        headers={'X-Content-Type-Options': 'nosniff'})

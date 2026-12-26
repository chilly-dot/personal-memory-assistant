"""Phase 1 mobile APIs. Bearer credentials never authorize other application APIs."""
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .. import devices, todo_sync, data_center
from ..todos import todo_store, TodoInput, TodoPatch

router = APIRouter()


class Claim(BaseModel):
    code: str = Field(pattern=r'^[a-fA-F0-9]{32}$', repr=False)
    name: str = Field(min_length=1, max_length=64, pattern=r'^\S(?:[^\x00-\x1f]*\S)?$')


class Approval(BaseModel):
    verification: str = Field(pattern=r'^\d{6}$')


class Operation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    operation_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    item_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    base_revision: int = Field(ge=0)
    action: Literal['create', 'update', 'complete', 'delete']
    values: dict = Field(default_factory=dict, max_length=12)

    @model_validator(mode='after')
    def valid_values(self):
        allowed = {'title', 'notes', 'due_at', 'priority', 'priority_mode', 'alarm_enabled', 'repeat'}
        if self.values.keys() - allowed: raise ValueError('本轮手机仅支持基础待办字段，不同步附件和执行指令')
        if self.action == 'create': TodoInput.model_validate(self.values)
        elif self.action == 'update':
            patch = TodoPatch.model_validate(self.values)
            if any(v is None for k,v in self.values.items() if k != 'due_at'): raise ValueError('只有截止时间可以清空')
            if patch.title is not None and not patch.title.strip(): raise ValueError('标题不能为空')
        elif self.values: raise ValueError('完成和删除不接受额外字段')
        return self


@router.post('/devices/invitations', status_code=201)
def invitation(): return devices.invite()


@router.post('/devices/workspace-invitations',status_code=201)
def workspace_invitation():return devices.invite(workspace=True)


@router.get('/devices')
def listing(): return {'devices': devices.list_devices()}


@router.post('/devices/{identity}/approve')
def approve(identity: str, data: Approval): return devices.decide(identity, True, data.verification)


@router.delete('/devices/{identity}')
def revoke(identity: str): return devices.decide(identity, False)


@router.post('/mobile/claim', status_code=201)
def claim(data: Claim): return devices.claim(data.code, data.name)


@router.get('/mobile/status')
def status(request: Request):
    record = request.scope['pm_device']
    result = {'device_id': record['id'], 'state': record['state'], 'account_id': record['account'],
            'expires_at': record['expires'], 'scopes': ['todos:read', 'todos:write']+(['workspace:sync'] if record.get('workspace') else [])}
    if record['state']=='approved':
        result['sync_report']=True
        data_center.daily_if_enabled()
    if record.get('workspace') and record['state']=='approved':
        result.update(workspace_kinds=mobile_workspace.enabled_kinds(),snapshot_protocol=1,delta_protocol=1)
    return result


class SyncReport(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    scope: Literal['todos','workspace']
    pending: int = Field(ge=0,le=50000)
    conflicts: int = Field(ge=0,le=50000)


@router.post('/mobile/progress')
def progress(data: SyncReport, request: Request):
    return data_center.report(request.scope['pm_device'],**data.model_dump())


@router.get('/devices/center')
def center():
    return data_center.overview()


class Schedule(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    enabled: bool


@router.put('/devices/recovery/automatic')
def automatic(data: Schedule):
    data_center.automatic(data.enabled)
    return {'ok':True}


@router.post('/devices/check-protection')
def check_protection():
    if data_center.daily_if_enabled() is False:
        raise HTTPException(503,'自动恢复点未创建，请检查磁盘空间和加密设置')
    return {'ok':True}


@router.post('/devices/recovery')
def checkpoint():
    return data_center.checkpoint()


@router.get('/devices/recovery/{identity}')
def preview(identity:str):
    return data_center.recover(identity)


class Restore(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    version: str = Field(pattern='^[a-f0-9]{64}$')
    groups: list[Literal['memory','todos','reminders','messages']] = Field(min_length=1,max_length=4)
    confirmed: bool


@router.post('/devices/recovery/{identity}')
async def restore(identity:str,data:Restore):
    import asyncio
    from ..memory.knowledge import locks
    if not data.confirmed:
        raise HTTPException(422,'请先核对恢复范围')
    async with locks.instance():
        result=await asyncio.to_thread(data_center.recover,identity,data.version,data.groups)
    await publish_workspace_change('recovery')
    return result


@router.get('/mobile/todos/changes')
def changes(after: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=200)):
    return todo_sync.pull(todo_store, after, limit)


@router.post('/mobile/todos/operations')
async def operation(data: Operation, request: Request):
    import asyncio
    try: result = await asyncio.to_thread(todo_sync.push,todo_store,request.scope['pm_device']['id'],data)
    except ValueError as exc: raise HTTPException(422, str(exc)) from exc
    from fastapi.responses import JSONResponse
    if result['ok']:
        await publish_workspace_change('todos')
    return JSONResponse(result, status_code=200 if result['ok'] else 409)


from .. import mobile_workspace

@router.get('/mobile/workspace/records')
def workspace_records(kind:str,offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=100),
                      known:str|None=Query(None,pattern='^[a-f0-9]{64}$'),
                      expected:str|None=Query(None,pattern='^[a-f0-9]{64}$'),delta:bool=False):
    return mobile_workspace.records(kind,offset,limit,known=known,expected=expected,delta=delta)


@router.post('/mobile/workspace/operations')
async def workspace_operation(data:mobile_workspace.Operation,request:Request):
    from ..memory.knowledge import locks
    from fastapi.responses import JSONResponse
    async with locks.instance():
        try:result=mobile_workspace.push(request.scope['pm_device']['id'],data)
        except ValueError as exc:raise HTTPException(getattr(exc,'status',422),'记录校验失败：'+str(exc)[:500]) from None
    if result['ok']:
        if data.kind == 'notification' and result.get('item',{}).get('id') == data.item_id:
            # The notification is already durable. Optional rules must not block its sync receipt.
            import asyncio
            from .. import plugins
            try:
                if plugins.available('inbox'):
                    from .inbox import on_notification
                    await asyncio.to_thread(on_notification, data.item_id)
            except HTTPException:
                pass  # Excluded sensitive message or authorization revoked.
            except Exception:
                import logging
                logging.getLogger(__name__).warning('Automatic inbox rule skipped. Review the inbox manually.')
        await publish_workspace_change(data.kind)
    return JSONResponse(result,status_code=200 if result['ok'] else 409)


@router.get('/mobile-workspace/records')
def browser_workspace_records(kind:str,offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=100)):
    return mobile_workspace.records(kind,offset,limit)


@router.post('/mobile-workspace/operations')
async def browser_workspace_operation(data:mobile_workspace.Operation,request:Request):
    from ..memory.knowledge import locks
    from fastapi.responses import JSONResponse
    async with locks.instance():
        try:result=mobile_workspace.push('browser-'+request.scope['pm_account_id'],data)
        except ValueError as exc:raise HTTPException(getattr(exc,'status',422),'记录校验失败：'+str(exc)[:500]) from None
    if result['ok']:await publish_workspace_change(data.kind)
    return JSONResponse(result,status_code=200 if result['ok'] else 409)


async def publish_workspace_change(kind):
    from ..events.bus import bus
    await bus.publish({'type':'mobile_sync','memory_type':'system','summary':'手机共享资料已更新','data':{'kind':kind}})

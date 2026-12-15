"""Phase 1 mobile APIs. Bearer credentials never authorize other application APIs."""
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .. import devices, todo_sync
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
    return {'device_id': record['id'], 'state': record['state'], 'account_id': record['account'],
            'expires_at': record['expires'], 'scopes': ['todos:read', 'todos:write']}


@router.get('/mobile/todos/changes')
def changes(after: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=200)):
    return todo_sync.pull(todo_store, after, limit)


@router.post('/mobile/todos/operations')
def operation(data: Operation, request: Request):
    try: result = todo_sync.push(todo_store, request.scope['pm_device']['id'], data)
    except ValueError as exc: raise HTTPException(422, str(exc)) from exc
    from fastapi.responses import JSONResponse
    return JSONResponse(result, status_code=200 if result['ok'] else 409)

import os
from typing import Literal
from starlette.concurrency import run_in_threadpool
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from .. import accounts as store
from .. import server_mode, server_sessions, cloud_security

router = APIRouter(prefix='/auth')


class Credentials(BaseModel):
    username: str
    password: str = Field(max_length=128,repr=False)
    code: str = Field(default='', max_length=64, repr=False)


class FactorRequest(BaseModel):
    action: Literal['setup','enable','disable']
    password: str = Field(max_length=128, repr=False)
    code: str = Field(default='', max_length=64, repr=False)


def cloud():
    return server_mode.enabled() and os.getenv('PM_CLOUD_SCHEDULER') == '1'


def registration():
    return not server_mode.enabled() or (not cloud() and os.getenv('PM_ALLOW_REGISTRATION','1') == '1')


@router.post('/factor')
def factor(req: FactorRequest, request: Request, response: Response):
    if not cloud():
        raise HTTPException(403, '验证器仅在私有云端启用')
    record = session_owner(request)
    server_mode.auth_attempt(request)
    label = server_sessions.browser(request)
    if not store.verify(record, req.password):
        cloud_security.failure(record['id'], label, '安全设置验证失败')
    result, token = cloud_security.configure(record['id'], request.cookies[store.COOKIE],
                                             label, req.action, req.code.strip())
    if token:
        set_cookie(response, token)
    return result


def session_owner(request):
    record=store.authenticated(request.cookies.get(store.COOKIE))
    if not record:raise HTTPException(401,'请先登录')
    expected=request.headers.get('x-pm-account')
    if expected is not None and expected!=record['id']:raise HTTPException(409,'账号已经切换，请刷新页面后管理会话')
    return record

@router.get('/sessions')
def sessions(request:Request):
    record=session_owner(request)
    if not server_mode.enabled():return {'sessions':[],'server_mode':False}
    from .. import server_sessions
    return {'sessions':server_sessions.list_for(record['id'],request.cookies.get(store.COOKIE)),
            'server_mode':True, 'cloud_mode':cloud(), 'mfa_enabled':'mfa' in record,
            'recovery_remaining':len(record.get('mfa',{}).get('recovery',[])),
            'events':server_sessions.history(record['id'])}

@router.delete('/sessions/{identity}')
def revoke_session(identity:str,request:Request,response:Response):
    record=session_owner(request)
    if not server_mode.enabled():raise HTTPException(409,'桌面版使用退出登录')
    from .. import server_sessions
    current=server_sessions.revoke_for(record['id'],identity,request.cookies.get(store.COOKIE))
    if current is None:raise HTTPException(404,'会话不存在或已过期')
    if current:response.delete_cookie(store.COOKIE,path='/')
    return {'ok':True,'current_revoked':current}


def set_cookie(response, token):
    response.set_cookie(store.COOKIE, token, httponly=True, samesite='strict',
                        secure=server_mode.enabled(),
                        max_age=server_mode.SESSION_SECONDS if server_mode.enabled() else 365 * 86400, path='/')


@router.get('/session')
def session(request: Request, response: Response):
    cookie = request.cookies.get(store.COOKIE)
    record = store.authenticated(cookie)
    if not cookie:
        record, token = store.remembered()
        if record:
            set_cookie(response, token)
    return {'authenticated': bool(record), 'server_mode': server_mode.enabled(),
            'cloud_mode':server_mode.enabled() and os.getenv('PM_CLOUD_SCHEDULER')=='1',
            'registration_enabled':registration(),
            'account': {'id': record['id'], 'username': record['username']} if record else None}


@router.post('/register')
async def register(req: Credentials, response: Response, request: Request):
    server_mode.auth_attempt(request)
    if not registration():
        raise HTTPException(403,'该个人服务未开放注册，请使用服务管理员预先创建的账号登录')
    record = store.register(req.username, req.password)
    set_cookie(response, await store.activate(record))
    return {'account': {'id': record['id'], 'username': record['username']}}


@router.post('/login')
async def login(req: Credentials, response: Response, request: Request):
    server_mode.auth_attempt(request)
    name = store.username(req.username)
    record = next((a for a in store.accounts() if a['username'] == name), None)
    if not record and server_mode.enabled():
        await run_in_threadpool(store.digest, req.password, bytes(32))
    if not await run_in_threadpool(store.verify, record, req.password):
        if record and server_mode.enabled():
            with server_sessions.connection() as db:
                server_sessions.audit(db, record['id'], '密码验证失败', server_sessions.browser(request))
        raise HTTPException(401, '用户名或密码不正确')
    if server_mode.enabled():
        token = await run_in_threadpool(cloud_security.login, record, req.code.strip(), server_sessions.browser(request))
    else:
        token = await store.activate(record)
    set_cookie(response, token)
    return {'account': {'id': record['id'], 'username': record['username']}}


@router.post('/logout')
async def logout(request: Request, response: Response):
    session_owner(request)
    await store.logout(request.cookies.get(store.COOKIE))
    response.delete_cookie(store.COOKIE, path='/')
    return {'ok': True}


@router.get('/accounts')
def accounts(request: Request):
    record = store.authenticated(request.cookies.get(store.COOKIE))
    if not record:
        raise HTTPException(401, '请先登录')
    return {'accounts': [{'id': record['id'], 'username': record['username']}] if server_mode.enabled() else store.public_accounts()}

"""Local accounts, request scopes and upgrade-safe credential storage."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from .runtime_paths import ROOT_DATA_DIR, account_id, account_scope
from . import server_mode

COOKIE = 'pm_session'
ROUNDS = 600_000
LOCK = threading.RLock()
_busy: dict[str, dict[str, str]] = {}


def _read(name):
    path = ROOT_DATA_DIR / name
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def _write(name, value):
    ROOT_DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = ROOT_DATA_DIR / name
    tmp = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    try:
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def username(value):
    value = unicodedata.normalize('NFC', value.strip())
    if not 1 <= len(value) <= 32 or any(ord(c) < 32 for c in value):
        raise HTTPException(400, '用户名需为 1～32 个字符')
    return value


def digest(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, ROUNDS).hex()


def accounts():
    with LOCK:
        return _read('accounts.json').get('accounts', [])


def public_accounts():
    return [{'id': a['id'], 'username': a['username']} for a in accounts()]


def get_account(identity):
    return next((a for a in accounts() if a['id'] == identity), None)


def verify(record, password):
    return bool(record and hmac.compare_digest(record['password_hash'],
                                               digest(password, bytes.fromhex(record['salt']))))


def register(name, password):
    name = username(name)
    minimum = 10 if server_mode.enabled() else 6
    if not minimum <= len(password) <= 128:
        raise HTTPException(400, f'密码需为 {minimum}～128 个字符')
    salt = secrets.token_bytes(32)
    # Portable verifier lets independently registered accounts match without
    # reusing a password salt or persisting a plaintext password.
    portable = digest(password, hashlib.sha256(('personal-memory-backup-v1:' + name).encode()).digest())
    record = {'id': uuid4().hex, 'username': name, 'salt': salt.hex(),
              'password_hash': digest(password, salt), 'backup_verifier': portable,
              'kdf': 'pbkdf2-sha256', 'rounds': ROUNDS}
    with LOCK:
        records = accounts()
        if any(a['username'] == name for a in records):
            raise HTTPException(409, '该用户名已注册，请直接登录')
        assert_idle()
        records.append(record)
        _write('accounts.json', {'version': 1, 'accounts': records})
    return record


def _protect(data: bytes, decrypt=False):
    """Windows DPAPI protects the remembered token under this Windows user."""
    if sys.platform != 'win32':
        return data  # non-Windows development/test only
    import ctypes
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_byte))]
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    target = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise OSError(ctypes.get_last_error(), '本机登录凭据保护失败')
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel = ctypes.WinDLL('kernel32')
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


def session_record():
    with LOCK:
        return _read('local-session.json')


def authenticated(token):
    if server_mode.enabled():
        from .server_sessions import authenticate
        return authenticate(token)
    record = session_record()
    if token and record.get('token_hash') and hmac.compare_digest(
            hashlib.sha256(token.encode()).hexdigest(), record['token_hash']):
        return get_account(record.get('account_id'))
    return None


def remembered():
    if server_mode.enabled():
        return None, ''
    record = session_record()
    try:
        token = _protect(base64.b64decode(record.get('remembered', '')), True).decode()
        return (authenticated(token), token)
    except (ValueError, OSError, UnicodeError):
        return None, ''


def assert_idle():
    if server_mode.enabled():
        return
    from . import desktop
    if desktop.exiting:
        raise HTTPException(503, '软件正在退出，请稍后重新打开')
    active = session_record().get('account_id', '')
    if _busy.get(active):
        labels = list(dict.fromkeys(_busy[active].values()))
        raise HTTPException(409, '还有任务正在进行，请等待完成或先取消：' + '、'.join(labels))


async def activate(record):
    if server_mode.enabled():
        from .server_sessions import create
        return create(record['id'])
    with LOCK:
        assert_idle()
        old = session_record().get('account_id')
        token = secrets.token_urlsafe(48)
        _write('local-session.json', {'account_id': record['id'],
               'token_hash': hashlib.sha256(token.encode()).hexdigest(),
               'remembered': base64.b64encode(_protect(token.encode())).decode()})
    await revoke_events(old)
    return token


async def logout(token=None):
    if server_mode.enabled():
        from .server_sessions import revoke
        revoke(token)
        return
    with LOCK:
        assert_idle()
        old = session_record().get('account_id')
        _write('local-session.json', {})
    await revoke_events(old)


async def revoke_events(identity):
    if identity:
        from .events.bus import bus
        with account_scope(identity):
            await bus.publish({'type': 'account.revoked', 'data': {}})


@contextmanager
def busy(label, identity=None):
    identity = account_id.get() if identity is None else identity
    key = uuid4().hex
    with LOCK:
        from . import desktop
        if desktop.exiting:
            raise HTTPException(503, '软件正在退出，请稍后重新打开')
        _busy.setdefault(identity, {})[key] = label
    try:
        yield
    finally:
        with LOCK:
            _busy.get(identity, {}).pop(key, None)


def track_task(task, label):
    guard = busy(label)
    guard.__enter__()
    task.add_done_callback(lambda _: guard.__exit__(None, None, None))
    return task


def authorize_accounts(ids, passwords):
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or not isinstance(passwords, dict) or not all(isinstance(p, str) for p in passwords.values()):
        raise HTTPException(400, '账号选择或密码格式错误')
    identity = account_id.get()
    selected = list(dict.fromkeys(ids or [identity]))
    result = []
    for target in selected:
        if server_mode.enabled() and target != identity:
            raise HTTPException(403, '局域网模式只能管理自己的备份')
        record = get_account(target)
        if not record or (target != identity and not verify(record, passwords.get(target, ''))):
            raise HTTPException(403, '请选择已注册账号，并填写其他账号的正确密码')
        result.append(record)
    return result


def matching_account(identity):
    record = next((a for a in accounts() if a['username'] == identity.get('username')), None)
    proof=identity.get('backup_verifier','')
    known=([record['backup_verifier'],*record.get('backup_verifiers',[])[:10]] if record else [])
    if not record or not isinstance(proof,str) or not any(isinstance(v,str) and hmac.compare_digest(v,proof) for v in known):
        raise HTTPException(403, '备份账号与本机账号不匹配，请先注册与备份相同的用户名和密码')
    return record


class AccountMiddleware:
    def __init__(self, app, owner):
        self.app, self.owner = app, owner

    async def __call__(self, scope, receive, send):
        path = scope.get('path', '')
        if scope['type'] != 'http' or not path.startswith('/api/') or path.startswith('/api/auth/'):
            return await self.app(scope, receive, send)
        from starlette.requests import Request
        from starlette.responses import JSONResponse
        request = Request(scope)
        if path.startswith('/api/mobile/'):
            # Dedicated native-only protocol: never accept a browser cookie or
            # reuse a device bearer to authorize arbitrary APIs / execution tools.
            from . import devices
            from fastapi import HTTPException
            if not server_mode.enabled() and (request.url.hostname not in {'127.0.0.1', 'localhost', 'testserver'} or
                    (request.client and request.client.host not in {'127.0.0.1', '::1', 'testclient'})):
                return await JSONResponse({'detail': '移动接入需启用 HTTPS 服务模式'}, 403)(scope, receive, send)
            if request.headers.get('origin'):
                return await JSONResponse({'detail': '移动接口仅接受已授权的原生客户端'}, 403)(scope, receive, send)
            if path == '/api/mobile/claim' and request.method == 'POST':
                return await self.app(scope, receive, send)
            allowed = {('/api/mobile/progress', 'POST'), ('/api/mobile/status', 'GET'), ('/api/mobile/todos/changes', 'GET'), ('/api/mobile/todos/operations', 'POST')}
            workspace_paths = {('/api/mobile/workspace/records','GET'),('/api/mobile/workspace/operations','POST')}
            allowed |= workspace_paths
            if (path, request.method) not in allowed:
                return await JSONResponse({'detail': '设备权限不包含此操作'}, 403)(scope, receive, send)
            try:
                header = request.headers.get('authorization', '')
                record = devices.authenticate(header[7:] if header.startswith('Bearer ') else '', pending=path == '/api/mobile/status')
                if (path,request.method) in workspace_paths and not record.get('workspace'):
                    raise HTTPException(403,'请重新申请并批准资料同步权限；原待办授权不会自动扩大')
            except HTTPException as exc:
                return await JSONResponse({'detail': exc.detail}, exc.status_code)(scope, receive, send)
            from . import desktop
            if desktop.exiting:
                return await JSONResponse({'detail': '软件正在退出'}, 503)(scope, receive, send)
            with LOCK:
                if '旧版数据迁移' in _busy.get(record['account'], {}).values():
                    return await JSONResponse({'detail': '数据正在迁移，请稍后同步'}, 409)(scope, receive, send)
                guard = busy('手机待办同步', record['account'])
                guard.__enter__()
            with account_scope(record['account']):
                scope['pm_account_id'] = record['account']
                scope['pm_device'] = record
                try: return await self.app(scope, receive, send)
                finally: guard.__exit__(None, None, None)
        with LOCK:
            record = authenticated(request.cookies.get(COOKIE))
            legacy = not server_mode.enabled() and getattr(self.owner.state, 'allow_legacy_test_access', False) and not getattr(sys, 'frozen', False)
            if not record and not legacy:
                return await JSONResponse({'detail': '请先登录本地账号'}, 401)(scope, receive, send)
            identity = record['id'] if record else ''
            expected = request.headers.get('x-pm-account')
            if path == '/api/events':
                expected = request.query_params.get('account_id', expected)
            if expected is not None and expected != identity:
                return await JSONResponse({'detail': '账号已经切换，请重新打开页面'}, 409)(scope, receive, send)
            mutation = request.method not in {'GET', 'HEAD', 'OPTIONS'} or '/download' in path or '/file/' in path or path.startswith('/api/attachments/')
            from . import desktop
            if mutation and desktop.exiting:
                return await JSONResponse({'detail': '软件正在退出，请稍后重新打开'}, 503)(scope, receive, send)
            if mutation and '旧版数据迁移' in _busy.get(identity, {}).values():
                return await JSONResponse({'detail': '旧版数据正在迁移，请完成后再操作'}, 409)(scope, receive, send)
            guard = busy('上传、生成或导出任务', identity) if mutation else None
            if guard:
                guard.__enter__()
        with account_scope(identity):
            scope['pm_account_id'] = identity
            try:
                await self.app(scope, receive, send)
            finally:
                if guard:
                    guard.__exit__(None, None, None)

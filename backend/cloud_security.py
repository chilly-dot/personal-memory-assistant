"""Private cloud sign-in. Account updates use the single-worker account lock."""
import base64
import hashlib
import hmac
import secrets
import time

from fastapi import HTTPException

from . import accounts, server_sessions as sessions
from .secret_protection import _cloud_crypt


def totp(seed, step):
    mac = hmac.digest(seed, step.to_bytes(8, 'big'), 'sha1')
    offset = mac[-1] & 15
    number = int.from_bytes(mac[offset:offset+4], 'big') & 0x7fffffff
    return f'{number % 1000000:06d}'


def match(seed, code, last=-1):
    step = int(time.time()) // 30
    return next((n for n in (step, step-1, step+1) if n > last and
                 hmac.compare_digest(totp(seed, n).encode(), code.encode())), None)


def failure(identity, label, reason):
    with sessions.connection() as db:
        sessions.audit(db, identity, reason, label)
    raise HTTPException(401, '密码或验证码不正确，已用过的动态码请等待下一次刷新')


def save(record):
    data = accounts._read('accounts.json')
    index = next(i for i, item in enumerate(data['accounts']) if item['id'] == record['id'])
    data['accounts'][index] = record
    accounts._write('accounts.json', data)


def unseal(identity, blob):
    raw = _cloud_crypt(blob, decrypt=True)
    if raw[:-20] != b'pm-totp-v1:' + identity.encode():
        raise HTTPException(503, '验证器密钥无法读取')
    return raw[-20:]


def consume(record, code, label):
    factor = record['mfa']
    identity = record['id']
    if len(code) == 32 and sessions.digest(code) in factor['recovery']:
        factor['recovery'].remove(sessions.digest(code))
        return '使用恢复码登录'
    step = match(unseal(identity, bytes.fromhex(factor['seed'])), code, factor['last'])
    if step is None:
        failure(identity, label, '双因素验证失败')
    factor['last'] = step
    return '双因素登录成功'


def login(record, code, label):
    with accounts.LOCK:
        current = accounts.get_account(record['id'])
        if not current or current['password_hash'] != record['password_hash']:
            raise HTTPException(401, '请重新登录')
        event = '登录成功'
        if 'mfa' in current:
            if not code:
                raise HTTPException(401, '请输入验证器动态码或一次性恢复码', headers={'X-PM-MFA': 'required'})
            event = consume(current, code, label)
            save(current)
        return sessions.create(current['id'], label, event)


def configure(identity, token, label, action, code):
    with accounts.LOCK:
        record = sessions.authenticate(token)
        if not record or record['id'] != identity:
            raise HTTPException(401, '会话已失效')
        if ('mfa' in record) != (action == 'disable'):
            raise HTTPException(409, '验证状态已改变，请刷新后重试')
        if action == 'setup':
            seed = secrets.token_bytes(20)
            sealed = _cloud_crypt(b'pm-totp-v1:' + identity.encode() + seed)
            with sessions.connection() as db:
                db.execute('DELETE FROM enrollment WHERE expires<=?', (time.time(),))
                db.execute('INSERT OR REPLACE INTO enrollment VALUES (?,?,?,?)',
                           (identity, sessions.digest(token), sealed, time.time()+600))
                sessions.audit(db, identity, '开始绑定验证器', label)
            return {'secret': base64.b32encode(seed).decode()}, None
        codes = []
        if action == 'enable':
            with sessions.connection() as db:
                row = db.execute('SELECT seed FROM enrollment WHERE owner=? AND browser=? AND expires>?',
                                 (identity, sessions.digest(token), time.time())).fetchone()
            if not row:
                raise HTTPException(409, '绑定已过期，请重新开始')
            step = match(unseal(identity, row[0]), code)
            if step is None:
                failure(identity, label, '绑定验证失败')
            codes = [secrets.token_hex(16) for _ in range(8)]
            record['mfa'] = dict(seed=row[0].hex(), last=step, recovery=[sessions.digest(c) for c in codes])
        elif action == 'disable':
            consume(record, code, label)
            del record['mfa']
        else:
            raise HTTPException(400, '未知操作')
        # Invalidate stale sessions first. A failed account write leaves the old policy intact.
        with sessions.connection() as db:
            db.execute('DELETE FROM sessions WHERE account_id=?', (identity,))
        save(record)
        event = '开启双因素验证' if codes else '关闭双因素验证'
        return {'recovery_codes': codes}, sessions.create(identity, label, event)

"""Narrow device credentials, separate from browser sessions and general tool access."""
from contextlib import contextmanager
import hashlib
import secrets
import sqlite3
import time
from uuid import uuid4

from fastapi import HTTPException
from . import runtime_paths


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@contextmanager
def transaction():
    root = runtime_paths.ROOT_DATA_DIR
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / 'devices.sqlite3', timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS invitations (hash TEXT PRIMARY KEY, account TEXT NOT NULL, expires INTEGER NOT NULL)')
        db.execute('''CREATE TABLE IF NOT EXISTS devices (id TEXT PRIMARY KEY, account TEXT NOT NULL,
            name TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL, verification TEXT NOT NULL,
            state TEXT NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL, last_seen INTEGER)''')
        for table in ('invitations','devices'):
            if 'workspace' not in {r[1] for r in db.execute('PRAGMA table_info('+table+')')}:
                db.execute('ALTER TABLE '+table+' ADD COLUMN workspace INTEGER NOT NULL DEFAULT 0')
        yield db
        db.execute('COMMIT')
    except BaseException:
        if db.in_transaction: db.execute('ROLLBACK')
        raise
    finally:
        db.close()


def invite(workspace=False):
    code = secrets.token_hex(16)
    now = int(time.time())
    with transaction() as db:
        db.execute('DELETE FROM invitations WHERE expires<=? OR account=?', (now, runtime_paths.account_id.get()))
        db.execute('INSERT INTO invitations(hash,account,expires,workspace) VALUES (?,?,?,?)', (digest(code), runtime_paths.account_id.get(), now + 300,int(workspace)))
    return {'code': code, 'expires_at': now + 300, 'scopes': ['todos:read', 'todos:write']+(['workspace:sync'] if workspace else [])}


def claim(code, name):
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    identity = uuid4().hex
    verification = f'{secrets.randbelow(1000000):06d}'
    with transaction() as db:
        row = db.execute('SELECT account,workspace FROM invitations WHERE hash=? AND expires>?', (digest(code.lower().strip()), now)).fetchone()
        if not row: raise HTTPException(401, '配对码无效或已过期')
        if db.execute("SELECT count(*) FROM devices WHERE account=? AND state='approved' AND expires>?", (row['account'], now)).fetchone()[0] >= 20:
            raise HTTPException(409, '最多授权20台设备，请先撤销不用的设备')
        db.execute('DELETE FROM invitations WHERE hash=?', (digest(code.lower().strip()),))
        db.execute("UPDATE devices SET state='revoked' WHERE account=? AND state='pending'", (row['account'],))
        db.execute('INSERT INTO devices(id,account,name,token_hash,verification,state,created,expires,last_seen,workspace) VALUES (?,?,?,?,?,?,?,?,NULL,?)',
                   (identity, row['account'], name, digest(token), verification, 'pending', now, now + 600,row['workspace']))
    return {'device_id': identity, 'token': token, 'verification': verification, 'state': 'pending'}


def authenticate(token, *, pending=False):
    if not token or len(token) > 128: raise HTTPException(401, '设备凭据无效')
    now = int(time.time())
    with transaction() as db:
        row = db.execute('SELECT * FROM devices WHERE token_hash=?', (digest(token),)).fetchone()
        if not row or row['state'] == 'revoked' or row['expires'] <= now:
            raise HTTPException(401, '设备授权已失效，请重新配对；本地未同步内容仍保留')
        if row['state'] != 'approved' and not pending:
            raise HTTPException(403, '请先在电脑端核对验证码并批准设备')
        db.execute('UPDATE devices SET last_seen=? WHERE id=?', (now, row['id']))
        return dict(row)


def list_devices():
    with transaction() as db:
        rows = db.execute('SELECT id,name,verification,state,created,expires,last_seen,workspace FROM devices WHERE account=? ORDER BY created DESC',
                          (runtime_paths.account_id.get(),)).fetchall()
        return [dict(row) for row in rows]


def decide(identity, approve, verification=''):
    now = int(time.time())
    with transaction() as db:
        row = db.execute('SELECT * FROM devices WHERE id=? AND account=?', (identity, runtime_paths.account_id.get())).fetchone()
        if not row: raise HTTPException(404, '设备不存在')
        if approve:
            if row['state'] != 'pending' or row['expires'] <= now: raise HTTPException(409, '配对申请已失效')
            if not secrets.compare_digest(row['verification'], verification): raise HTTPException(409, '验证码不匹配')
        db.execute('UPDATE devices SET state=?,expires=? WHERE id=?', ('approved' if approve else 'revoked', now + 90*86400 if approve else now, identity))
    return {'ok': True}

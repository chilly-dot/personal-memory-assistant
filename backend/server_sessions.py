"""Independent, expiring browser sessions. Only token digests reach disk."""
import hashlib
import secrets
import sqlite3
import time
from contextlib import contextmanager

from . import accounts
from .server_mode import SESSION_SECONDS


@contextmanager
def connection():
    root = accounts.ROOT_DATA_DIR
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / 'sessions.sqlite3', timeout=15)
    try:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, account_id TEXT NOT NULL, expires REAL NOT NULL, created REAL NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS browsers (digest TEXT PRIMARY KEY, label TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS security_log (id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT, event TEXT, label TEXT, stamp REAL)')
        db.execute('CREATE INDEX IF NOT EXISTS security_owner ON security_log(owner,id)')
        db.execute('CREATE TABLE IF NOT EXISTS enrollment (owner TEXT PRIMARY KEY, browser TEXT, seed BLOB, expires REAL)')
        db.execute('CREATE TRIGGER IF NOT EXISTS forget_browser AFTER DELETE ON sessions BEGIN DELETE FROM browsers WHERE digest=OLD.digest; DELETE FROM enrollment WHERE browser=OLD.digest; END')
        with db:
            yield db
    finally:
        db.close()


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def browser(request):
    ua = request.headers.get('user-agent', '').lower()
    system = next((v for v in ('Android', 'iPhone', 'iPad', 'Windows', 'Macintosh', 'Linux')
                   if v.lower() in ua), '其他系统')
    client = next((label for tag, label in [('edg/', 'Edge'), ('firefox/', 'Firefox'),
                   ('chrome/', 'Chrome'), ('safari/', 'Safari')] if tag in ua), '其他客户端')
    return system + ' · ' + client


def audit(db, identity, event, label=''):
    db.execute('INSERT INTO security_log(owner,event,label,stamp) VALUES(?,?,?,?)',
               (identity, event, label, time.time()))
    db.execute('DELETE FROM security_log WHERE owner=? AND id IN '
               '(SELECT id FROM security_log WHERE owner=? ORDER BY id DESC LIMIT -1 OFFSET 200)',
               (identity, identity))


def history(identity):
    with connection() as db:
        rows = db.execute('SELECT id,event,label,stamp FROM security_log WHERE owner=? ORDER BY id DESC LIMIT 30',
                          (identity,)).fetchall()
    return [dict(id=i, event=e, device=d, time=t) for i,e,d,t in rows]


ACCOUNT_EVENTS = {
    ('POST', '/api/devices/invitations'): '创建手机配对邀请',
    ('POST', '/api/devices/workspace-invitations'): '创建资料同步邀请',
    ('POST', '/api/devices/{identity}/approve'): '批准手机接入',
    ('DELETE', '/api/devices/{identity}'): '撤销手机授权',
    ('POST', '/api/backup/export'): '请求导出备份',
    ('GET', '/api/backup/export/jobs/{job_id}/download'): '请求下载备份',
    ('POST', '/api/backup/import'): '恢复个人备份',
    ('POST', '/api/conversation-agent/tasks/{identity}/approve'): '处理智能体操作审批',
}


def record_action(identity, event, label):
    with connection() as db:
        audit(db, identity, event, label)


def create(identity, label='', event='登录成功'):
    token = secrets.token_urlsafe(48)
    now = time.time()
    with connection() as db:
        db.execute('DELETE FROM sessions WHERE expires <= ?', (now,))
        # Bound abandoned browser sessions without invalidating normal concurrent use.
        db.execute('DELETE FROM sessions WHERE digest IN (SELECT digest FROM sessions WHERE account_id=? ORDER BY created DESC LIMIT -1 OFFSET 19)', (identity,))
        db.execute('INSERT INTO sessions VALUES (?,?,?,?)', (digest(token), identity, now + SESSION_SECONDS, now))
        db.execute('INSERT INTO browsers VALUES (?,?)', (digest(token), label))
        audit(db, identity, event, label)
    return token


def authenticate(token):
    if not token or len(token) > 256:
        return None
    with connection() as db:
        row = db.execute('SELECT account_id FROM sessions WHERE digest=? AND expires>?', (digest(token), time.time())).fetchone()
    return accounts.get_account(row[0]) if row else None


def revoke(token):
    if token:
        with connection() as db:
            row = db.execute('SELECT account_id FROM sessions WHERE digest=?', (digest(token),)).fetchone()
            if row:
                audit(db, row[0], '退出登录')
            db.execute('DELETE FROM sessions WHERE digest=?', (digest(token),))

def public_id(value):
    return hashlib.sha256(('session-public:'+value).encode()).hexdigest()[:32]

def list_for(identity,current):
    with connection() as db:
        rows=db.execute('SELECT digest,created,expires,label FROM sessions LEFT JOIN browsers USING(digest) WHERE account_id=? AND expires>? ORDER BY created DESC',(identity,time.time())).fetchall()
    return [{'id':public_id(d),'device':label or '未知设备','created_at':created,'expires_at':expires,'current':bool(current) and d==digest(current)} for d,created,expires,label in rows]

def revoke_for(identity,session_id,current):
    with connection() as db:
        rows=db.execute('SELECT digest FROM sessions WHERE account_id=? AND expires>?',(identity,time.time())).fetchall()
        found=next((r[0] for r in rows if public_id(r[0])==session_id),None)
        if found is None:return None
        db.execute('DELETE FROM sessions WHERE digest=? AND account_id=?',(found,identity))
        audit(db, identity, '撤销浏览器会话')
    return bool(current) and found==digest(current)

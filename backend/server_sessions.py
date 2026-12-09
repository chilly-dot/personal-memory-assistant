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
        with db:
            yield db
    finally:
        db.close()


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create(identity):
    token = secrets.token_urlsafe(48)
    now = time.time()
    with connection() as db:
        db.execute('DELETE FROM sessions WHERE expires <= ?', (now,))
        # Bound abandoned browser sessions without invalidating normal concurrent use.
        db.execute('DELETE FROM sessions WHERE digest IN (SELECT digest FROM sessions WHERE account_id=? ORDER BY created DESC LIMIT -1 OFFSET 19)', (identity,))
        db.execute('INSERT INTO sessions VALUES (?,?,?,?)', (digest(token), identity, now + SESSION_SECONDS, now))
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
            db.execute('DELETE FROM sessions WHERE digest=?', (digest(token),))

def public_id(value):
    return hashlib.sha256(('session-public:'+value).encode()).hexdigest()[:32]

def list_for(identity,current):
    with connection() as db:
        rows=db.execute('SELECT digest,created,expires FROM sessions WHERE account_id=? AND expires>? ORDER BY created DESC',(identity,time.time())).fetchall()
    return [{'id':public_id(d),'created_at':created,'expires_at':expires,'current':bool(current) and d==digest(current)} for d,created,expires in rows]

def revoke_for(identity,session_id,current):
    with connection() as db:
        rows=db.execute('SELECT digest FROM sessions WHERE account_id=? AND expires>?',(identity,time.time())).fetchall()
        found=next((r[0] for r in rows if public_id(r[0])==session_id),None)
        if found is None:return None
        db.execute('DELETE FROM sessions WHERE digest=? AND account_id=?',(found,identity))
    return bool(current) and found==digest(current)

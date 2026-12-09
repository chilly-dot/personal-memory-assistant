"""Shared team repository. Every operation checks live membership inside its transaction.

Personal profile stores are never searched by this module. Team documents are explicit
copies owned by the organization and survive the departure of their original author.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import re
import secrets
import sqlite3
import time
import threading
import weakref
from uuid import uuid4

from fastapi import HTTPException
from . import runtime_paths, accounts

ROLES = {'owner': 3, 'admin': 2, 'editor': 1, 'viewer': 0}
_writers = weakref.WeakValueDictionary()
_readers = weakref.WeakValueDictionary()
_writers_guard = threading.Lock()


def _writer_lock():
    # Serialize local writers before SQLite's busy/backoff loop. Readers stay independent;
    # SQLite still arbitrates writers in other processes. Weak entries follow DB lifetime.
    key = str((runtime_paths.ROOT_DATA_DIR / 'teams.sqlite3').resolve())
    with _writers_guard:
        lock = _writers.get(key)
        if lock is None:
            lock = threading.RLock()
            _writers[key] = lock
        return lock


def _reader_limit():
    # Bound CPU-heavy lexical snapshots; avoid 16 Python ranking loops competing
    # for the same interpreter. This is per database, not a write lock.
    key = str((runtime_paths.ROOT_DATA_DIR / 'teams.sqlite3').resolve())
    with _writers_guard:
        limit = _readers.get(key)
        if limit is None:
            limit = threading.BoundedSemaphore(4)
            _readers[key] = limit
        return limit


def actor():
    identity = runtime_paths.account_id.get()
    if not identity or not accounts.get_account(identity):
        raise HTTPException(401, '请先登录')
    return identity


@contextmanager
def transaction():
    with _writer_lock():
        with _write_transaction() as db:
            yield db


@contextmanager
def _write_transaction():
    root = runtime_paths.ROOT_DATA_DIR
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / 'teams.sqlite3', timeout=20)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA synchronous=FULL')
        # WAL lets a retrieval snapshot coexist with short committed writes.
        if db.execute('PRAGMA journal_mode').fetchone()[0]!='wal':
            db.execute('PRAGMA journal_mode=WAL')
        if db.execute('PRAGMA user_version').fetchone()[0] > 4:
            raise RuntimeError('团队数据库版本高于当前程序，请使用新版程序')
        db.executescript('''
            CREATE TABLE IF NOT EXISTS organizations(id TEXT PRIMARY KEY,name TEXT NOT NULL,created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS members(org TEXT REFERENCES organizations(id),account TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN ('owner','admin','editor','viewer')),PRIMARY KEY(org,account));
            CREATE UNIQUE INDEX IF NOT EXISTS sole_owner ON members(org) WHERE role='owner';
            CREATE TABLE IF NOT EXISTS spaces(id TEXT PRIMARY KEY,org TEXT NOT NULL REFERENCES organizations(id),name TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY,space TEXT NOT NULL REFERENCES spaces(id),title TEXT NOT NULL,body TEXT NOT NULL,author TEXT NOT NULL,version INTEGER NOT NULL,created TEXT NOT NULL,updated TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS document_space ON documents(space);
            CREATE VIRTUAL TABLE IF NOT EXISTS document_search USING fts5(id UNINDEXED,space UNINDEXED,title,body);
            CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,document TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,name TEXT NOT NULL,size INTEGER NOT NULL,sha256 TEXT NOT NULL,content BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS invites(digest TEXT PRIMARY KEY,org TEXT NOT NULL REFERENCES organizations(id),role TEXT NOT NULL,expires REAL NOT NULL,creator TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT,org TEXT NOT NULL,actor TEXT NOT NULL,action TEXT NOT NULL,object TEXT NOT NULL,created TEXT NOT NULL,details TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS team_restores(account TEXT NOT NULL,token TEXT NOT NULL,org TEXT NOT NULL REFERENCES organizations(id),backup_id TEXT NOT NULL,created TEXT NOT NULL,PRIMARY KEY(account,token));
            CREATE TABLE IF NOT EXISTS document_origins(document TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,backup_id TEXT NOT NULL,original_document TEXT NOT NULL,original_author TEXT NOT NULL,original_version INTEGER NOT NULL);
        ''')
        db.execute('BEGIN IMMEDIATE')
        from . import team_index
        team_index.ensure(db)
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def read_transaction():
    with _reader_limit():
        with _read_snapshot() as db:
            yield db


@contextmanager
def _read_snapshot():
    """Read-only snapshot; migrate through the normal writer before opening it."""
    path=runtime_paths.ROOT_DATA_DIR/'teams.sqlite3'
    if not path.exists():
        with transaction():pass
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=20)
    db.row_factory=sqlite3.Row
    try:
        version=db.execute('PRAGMA user_version').fetchone()[0]
        if version>4:raise RuntimeError('团队数据库版本高于当前程序，请使用新版程序')
        if version<4:
            db.close()
            with transaction():pass
            db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=20)
            db.row_factory=sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        yield db
    finally:db.close()


def now():
    return datetime.now(timezone.utc).isoformat()


def audit(db, org, action, target, **details):
    db.execute('INSERT INTO audit(org,actor,action,object,created,details) VALUES (?,?,?,?,?,?)',
               (org, actor(), action, target, now(), json.dumps(details, ensure_ascii=False)))


def member(db, org, minimum='viewer'):
    row = db.execute('SELECT role FROM members WHERE org=? AND account=?', (org, actor())).fetchone()
    if not row:
        raise HTTPException(404, '团队不存在或你已没有访问权限')
    if ROLES[row['role']] < ROLES[minimum]:
        raise HTTPException(403, '当前角色没有此操作权限')
    return row['role']


def space_access(db, space, minimum='viewer'):
    row = db.execute('SELECT * FROM spaces WHERE id=?', (space,)).fetchone()
    if not row:
        raise HTTPException(404, '共享空间不存在或已移除')
    member(db, row['org'], minimum)
    return dict(row)


def access(space,minimum='viewer'):
    with transaction() as db:
        return space_access(db, space,minimum)


def overview():
    with transaction() as db:
        identity = actor()
        orgs = [dict(r) for r in db.execute('SELECT o.*,m.role FROM organizations o JOIN members m ON o.id=m.org WHERE m.account=? ORDER BY o.created', (identity,))]
        spaces = [dict(r) for r in db.execute('SELECT s.*,m.role FROM spaces s JOIN members m ON m.org=s.org WHERE m.account=? ORDER BY s.rowid', (identity,))]
        return {'organizations': orgs, 'spaces': spaces, 'roles': ROLES}


def create_org(name):
    identity, org, space = actor(), uuid4().hex, uuid4().hex
    with transaction() as db:
        if db.execute('SELECT count(*) FROM members WHERE account=?', (identity,)).fetchone()[0] >= 100:
            raise HTTPException(409, '每个账号最多加入 100 个团队')
        db.execute('INSERT INTO organizations VALUES (?,?,?)', (org, name, now()))
        db.execute('INSERT INTO members VALUES (?,?,?)', (org, identity, 'owner'))
        db.execute('INSERT INTO spaces VALUES (?,?,?)', (space, org, '共享知识库'))
        audit(db, org, 'organization.create', org)
    return {'id': org, 'space_id': space}


def create_space(org, name):
    identity = uuid4().hex
    with transaction() as db:
        member(db, org, 'admin')
        if db.execute('SELECT count(*) FROM spaces WHERE org=?', (org,)).fetchone()[0] >= 100:
            raise HTTPException(409, '团队最多创建 100 个空间')
        db.execute('INSERT INTO spaces VALUES (?,?,?)', (identity, org, name))
        audit(db, org, 'space.create', identity)
    return {'id': identity}


def members(org):
    with transaction() as db:
        member(db, org)
        names = {a['id']: a['username'] for a in accounts.accounts()}
        return [dict(r) | {'username': names.get(r['account'], '已注销账号')} for r in db.execute('SELECT account,role FROM members WHERE org=? ORDER BY rowid', (org,))]


def invite(org, role):
    token = secrets.token_urlsafe(32)
    with transaction() as db:
        own = member(db, org, 'admin')
        if role not in {'viewer', 'editor', 'admin'} or (role == 'admin' and own != 'owner'):
            raise HTTPException(403, '只有负责人可以邀请管理员')
        db.execute('DELETE FROM invites WHERE expires<=?', (time.time(),))
        if db.execute('SELECT count(*) FROM invites WHERE org=?', (org,)).fetchone()[0] >= 100:
            raise HTTPException(409, '有效邀请过多，请先撤销旧邀请')
        expires = time.time() + 86400
        db.execute('INSERT INTO invites VALUES (?,?,?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), org, role, expires, actor()))
        audit(db, org, 'invite.create', org, role=role)
    return {'token': token, 'expires_at': expires}


def join(token):
    with transaction() as db:
        digest = hashlib.sha256(token.encode()).hexdigest()
        row = db.execute('SELECT * FROM invites WHERE digest=? AND expires>?', (digest, time.time())).fetchone()
        if not row:
            raise HTTPException(404, '邀请无效、已使用或已过期')
        if db.execute('SELECT 1 FROM members WHERE org=? AND account=?', (row['org'], actor())).fetchone():
            raise HTTPException(409, '你已加入该团队')
        # Downgraded/removed administrators cannot leave powerful outstanding invites.
        creator = db.execute('SELECT role FROM members WHERE org=? AND account=?', (row['org'], row['creator'])).fetchone()
        if not creator or ROLES[creator['role']] < (3 if row['role'] == 'admin' else 2):
            raise HTTPException(404, '邀请已失效，请联系团队管理员')
        if db.execute('SELECT count(*) FROM members WHERE account=?', (actor(),)).fetchone()[0] >= 100:
            raise HTTPException(409, '每个账号最多加入 100 个团队')
        db.execute('INSERT INTO members VALUES (?,?,?)', (row['org'], actor(), row['role']))
        db.execute('DELETE FROM invites WHERE digest=?', (digest,))
        audit(db, row['org'], 'member.join', actor(), role=row['role'])
        return {'organization': row['org']}


def revoke_invites(org):
    with transaction() as db:
        member(db, org, 'admin')
        db.execute('DELETE FROM invites WHERE org=?', (org,))
        audit(db, org, 'invite.revoke_all', org)


def change_member(org, target, role):
    with transaction() as db:
        own = member(db, org, 'admin')
        old = db.execute('SELECT role FROM members WHERE org=? AND account=?', (org, target)).fetchone()
        if not old:
            raise HTTPException(404, '成员不存在')
        if old['role'] == 'owner' or role == 'owner' or (own != 'owner' and (old['role'] == 'admin' or role == 'admin')):
            raise HTTPException(403, '负责人需通过移交操作变更；管理员不能变更管理员权限')
        if role is None:
            db.execute('DELETE FROM members WHERE org=? AND account=?', (org, target))
        else:
            if role not in ROLES:
                raise HTTPException(422, '角色无效')
            db.execute('UPDATE members SET role=? WHERE org=? AND account=?', (role, org, target))
        db.execute('DELETE FROM invites WHERE org=? AND creator=?', (org, target))
        audit(db, org, 'member.remove' if role is None else 'member.role', target, role=role)


def transfer(org, target):
    with transaction() as db:
        member(db, org, 'owner')
        if target == actor() or not db.execute('SELECT 1 FROM members WHERE org=? AND account=?', (org, target)).fetchone():
            raise HTTPException(422, '请选择另一位现有团队成员')
        db.execute("UPDATE members SET role='admin' WHERE org=? AND account=?", (org, actor()))
        db.execute("UPDATE members SET role='owner' WHERE org=? AND account=?", (org, target))
        audit(db, org, 'ownership.transfer', target)


def tokens(text):
    pieces = re.findall(r'[a-z0-9_]+|[\u3400-\u9fff]+', text.casefold())
    result = []
    for part in pieces:
        if re.match('[\u3400-\u9fff]', part):
            result.extend(part[i:i+2] for i in range(max(1, len(part)-1)))
        else:
            result.append(part[:100])
    return list(dict.fromkeys(result))


def document(db, identity, minimum='viewer'):
    row = db.execute('SELECT * FROM documents WHERE id=?', (identity,)).fetchone()
    if not row:
        raise HTTPException(404, '共享资料不存在')
    space_access(db, row['space'], minimum)
    return dict(row)


def save_document(space, title, body, identity=None, version=None, file=None):
    with transaction() as db:
        s = space_access(db, space, 'editor')
        if identity:
            old = document(db, identity, 'editor')
            if old['space'] != space:
                raise HTTPException(404, '资料不属于此空间')
            if old['version'] != version:
                raise HTTPException(409, '资料已被他人修改，请重新打开后再保存')
            db.execute('UPDATE documents SET title=?,body=?,version=version+1,updated=? WHERE id=?', (title, body, now(), identity))
            db.execute('DELETE FROM document_search WHERE id=?', (identity,))
        else:
            if db.execute('SELECT count(*) FROM documents WHERE space=?', (space,)).fetchone()[0] >= 10000:
                raise HTTPException(409, '单个空间资料达到 10000 条上限')
            identity = uuid4().hex
            db.execute('INSERT INTO documents VALUES (?,?,?,?,?,?,?,?)', (identity, space, title, body, actor(), 1, now(), now()))
        db.execute('INSERT INTO document_search VALUES (?,?,?,?)', (identity, space, ' '.join(tokens(title)), ' '.join(tokens(body))))
        from . import team_index
        current_version = db.execute('SELECT version FROM documents WHERE id=?', (identity,)).fetchone()[0]
        team_index.index_document(db, identity, space, title, body, current_version)
        if file:
            name, content = file
            fid = uuid4().hex
            db.execute('INSERT INTO files VALUES (?,?,?,?,?,?)', (fid, identity, name, len(content), hashlib.sha256(content).hexdigest(), content))
        audit(db, s['org'], 'document.update' if version is not None else 'document.publish', identity)
        result=document(db, identity)
    from . import team_semantic_warmup
    team_semantic_warmup.enqueue(runtime_paths.ROOT_DATA_DIR,result,runtime_paths.account_id.get())
    return result


def list_documents(space):
    with transaction() as db:
        space_access(db, space)
        return [dict(r) for r in db.execute('SELECT id,space,title,author,version,created,updated FROM documents WHERE space=? ORDER BY updated DESC LIMIT 200', (space,))]


def read_document(identity):
    with transaction() as db:
        row = document(db, identity)
        row['files'] = [dict(r) for r in db.execute('SELECT id,name,size,sha256 FROM files WHERE document=?', (identity,))]
        org = space_access(db, row['space'])['org']
        audit(db, org, 'document.read', identity)
        return row


def remove_document(identity, version):
    with transaction() as db:
        row = document(db, identity, 'editor')
        if row['version'] != version:
            raise HTTPException(409, '资料已更新，请刷新后再删除')
        db.execute('DELETE FROM document_search WHERE id=?', (identity,))
        from . import team_index
        team_index.remove(db, identity)
        db.execute('DELETE FROM documents WHERE id=?', (identity,))
        audit(db, space_access(db, row['space'])['org'], 'document.delete', identity)


def download(identity):
    with transaction() as db:
        row = db.execute('SELECT * FROM files WHERE id=?', (identity,)).fetchone()
        if not row:
            raise HTTPException(404, '共享附件不存在')
        doc = document(db, row['document'])
        audit(db, space_access(db, doc['space'])['org'], 'file.download', identity)
        return dict(row)


def search(space, query, k=5, *, diagnostics=None):
    from . import team_retrieval as retrieval
    from . import team_retrieval_cache as cache,team_semantic as semantic
    k = max(1, min(20, int(k)))
    words = retrieval.query_terms(query)
    with read_transaction() as db:
        s = space_access(db, space)
        candidate_start = time.perf_counter()
        identity=cache.key(db,space,query,retrieval.POLICY)
        cached=cache.get(identity)
        if cached is None:
            detail={}
            rows = retrieval.candidates(db, space, query, words, detail)
            candidate_end = time.perf_counter()
            rows = retrieval.rerank(rows, words, query, 20)
            detail.update(candidate_ms=round((candidate_end-candidate_start)*1000,3),
                          rerank_excerpt_ms=round((time.perf_counter()-candidate_end)*1000,3),cache_hit=False)
            cache.put(identity,rows,detail)
        else:
            rows,detail=cached
            detail.update(cache_hit=True,candidate_ms=0.,rerank_excerpt_ms=0.)
        if diagnostics is not None:
            diagnostics.update(detail)
        # Long multi-part questions can still explicitly name a title entity.
        # Keep those anchored lexical results ahead of cross-script neighbours.
        anchors=set(detail.get('anchor_terms',[]))
        anchored=any(anchors.intersection(title) and len(set(words).intersection(title))>=2
                     for title in (set(retrieval.tokenize(row['title'])) for row in rows))
        strong=rows and (max(row['query_coverage'] for row in rows)>=.75 or anchored)
        lexical=rows
        expand=not (strong or retrieval.literal_query(query) or not words or not semantic.available())
        cache_root=str(runtime_paths.ROOT_DATA_DIR.resolve()) if expand else ''
        documents=[dict(r,_vector_cache_root=cache_root) for r in db.execute('SELECT id,space,title,body,version FROM documents WHERE space=?',(space,))] if expand else []
    # Both expensive lexical reads and CPU inference stay outside the writer.
    matches=[]
    if expand:
        start=time.perf_counter()
        try:matches=semantic.search(documents,query,20,diagnostics)
        except Exception:
            if diagnostics is not None:diagnostics['semantic_status']='unavailable'
        if diagnostics is not None:diagnostics['semantic_ms']=round((time.perf_counter()-start)*1000,3)
        if matches:
            from . import team_reranker
            rerank_start=time.perf_counter()
            try:matches=team_reranker.rerank(documents,query,matches,diagnostics)
            except Exception:
                if diagnostics is not None:diagnostics['rerank_status']='unavailable'
            if diagnostics is not None:diagnostics['rerank_ms']=round((time.perf_counter()-rerank_start)*1000,3)
    with transaction() as db:
        s=space_access(db,space)  # Membership may have changed during inference.
        rows=[]
        for match in matches:
            current=db.execute('SELECT id,space,title,body,version FROM documents WHERE space=? AND id=? AND version=?',
                               (space,match['id'],match['version'])).fetchone()
            if current:rows.append(semantic.evidence(dict(current),match))
        # Weak lexical candidates remain useful if local inference is absent or
        # fails. Revalidate their versions after releasing the original lock.
        seen={r['id'] for r in rows}
        for old in lexical:
            if old['id'] in seen:continue
            live=db.execute('SELECT 1 FROM documents WHERE space=? AND id=? AND version=?',
                            (space,old['id'],old['version'])).fetchone()
            if live:rows.append(old);seen.add(old['id'])
        rows=rows[:k]
        audit(db,s['org'],'document.search',space,results=len(rows))
        return rows


def audit_log(org, before=9223372036854775807):
    with transaction() as db:
        member(db, org, 'admin')
        rows = [dict(r) for r in db.execute('SELECT * FROM audit WHERE org=? AND seq<? ORDER BY seq DESC LIMIT 100', (org, before))]
        for row in rows:
            row['details'] = json.loads(row['details'])
        return rows

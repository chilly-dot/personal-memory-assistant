"""Bounded team HTTP metadata and organization-only diagnostics; never request bodies."""
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import io
import json
import math
import sqlite3
import threading
import time
import zipfile

from fastapi import HTTPException
from . import runtime_paths, collaboration as teams
from .version import VERSION

MAX_UPLOAD = 130*1024*1024
_workers = threading.BoundedSemaphore(2)
_lock = threading.Lock()
_accounts = set()


@contextmanager
def readonly(path):
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2)
    try:
        yield db
    finally:
        db.close()


def request_org(path):
    """Resolve an authorized organization before the handler, including later 403s."""
    parts = path.strip('/').split('/')
    if len(parts) < 4 or parts[:2] != ['api', 'teams']:
        return None
    root = runtime_paths.ROOT_DATA_DIR/'teams.sqlite3'
    if not root.exists():
        return None
    identity = runtime_paths.account_id.get()
    with readonly(root) as db:
        kind, key = parts[2:4]
        if kind == 'organizations':
            org = key
        elif kind == 'spaces':
            row = db.execute('SELECT org FROM spaces WHERE id=?', (key,)).fetchone()
            org = row[0] if row else None
        elif kind == 'documents':
            row = db.execute('SELECT s.org FROM documents d JOIN spaces s ON d.space=s.id WHERE d.id=?', (key,)).fetchone()
            org = row[0] if row else None
        elif kind == 'files':
            row = db.execute('SELECT s.org FROM files f JOIN documents d ON f.document=d.id JOIN spaces s ON d.space=s.id WHERE f.id=?', (key,)).fetchone()
            org = row[0] if row else None
        else:
            return None
        return org if org and db.execute('SELECT 1 FROM members WHERE org=? AND account=?', (org, identity)).fetchone() else None


def record(org, route, method, status, duration, trace):
    root = runtime_paths.ROOT_DATA_DIR/'team-observations.sqlite3'
    db=sqlite3.connect(root, timeout=2)
    try:
        db.execute('CREATE TABLE IF NOT EXISTS observations(seq INTEGER PRIMARY KEY,org TEXT NOT NULL,route TEXT NOT NULL,method TEXT NOT NULL,status INTEGER NOT NULL,duration_ms REAL NOT NULL,created TEXT NOT NULL,trace TEXT NOT NULL)')
        db.execute('CREATE INDEX IF NOT EXISTS observations_org ON observations(org,seq)')
        db.execute('INSERT INTO observations(org,route,method,status,duration_ms,created,trace) VALUES (?,?,?,?,?,?,?)',
                   (org, route[:160], method, status, round(max(0,duration),2), teams.now(), trace))
        db.execute('DELETE FROM observations WHERE org=? AND seq NOT IN (SELECT seq FROM observations WHERE org=? ORDER BY seq DESC LIMIT 5000)', (org,org))
        db.execute('DELETE FROM observations WHERE seq < COALESCE((SELECT seq FROM observations ORDER BY seq DESC LIMIT 1 OFFSET 49999),0)')
        db.commit()
    finally:
        db.close()


class TeamOperationsMiddleware:
    """Runs inside AccountMiddleware so caller identity is valid for the whole request."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get('path', '')
        if scope['type'] != 'http' or not path.startswith('/api/teams/'):
            return await self.app(scope, receive, send)
        backup = '/backups/' in path
        identity = runtime_paths.account_id.get()
        acquired = False
        if backup:
            from starlette.responses import JSONResponse
            with _lock:
                acquired = identity not in _accounts and _workers.acquire(blocking=False)
                if acquired:
                    _accounts.add(identity)
            if not acquired:
                return await JSONResponse({'detail':'备份或恢复正在处理，请稍后重试'},409)(scope,receive,send)
        try:
            org = None
            if '/diagnostics' not in path:
                try:
                    org = await asyncio.to_thread(request_org, path)
                except Exception:
                    pass  # Observability must never break a business operation.
            start, status = time.perf_counter(), 500
            count = 0
            limit_exceeded = False
            async def limited_receive():
                nonlocal count, limit_exceeded
                message = await receive()
                if backup and message['type'] == 'http.request':
                    count += len(message.get('body',b''))
                    if count > MAX_UPLOAD:
                        limit_exceeded = True
                        raise HTTPException(413,'备份文件超过上传上限')
                return message
            async def wrapped(message):
                nonlocal status
                # Multipart parsers may translate receive errors into 400; retain
                # our explicit size-limit response and suppress their body.
                if limit_exceeded:
                    if message['type']=='http.response.start':
                        status=413
                        await JSONResponse({'detail':'备份文件超过上传上限'},413)(scope,receive,send)
                    return
                if message['type'] == 'http.response.start':
                    status = message['status']
                await send(message)
            try:
                if backup:
                    length = dict(scope.get('headers',[])).get(b'content-length',b'0')
                    if length.isdigit() and int(length)>MAX_UPLOAD:
                        return await JSONResponse({'detail':'备份文件超过上传上限'},413)(scope,receive,send)
                await self.app(scope, limited_receive, wrapped)
            finally:
                if org:
                    try:
                        from .diagnostics import trace_id
                        route = getattr(scope.get('route'),'path','/api/teams/unknown')
                        await asyncio.to_thread(record, org, route, scope['method'],status,
                                                (time.perf_counter()-start)*1000, trace_id.get())
                    except Exception:
                        pass
        finally:
            if acquired:
                with _lock:
                    _accounts.discard(identity)
                    _workers.release()


def snapshot(org):
    with teams.transaction() as db:
        teams.member(db,org,'admin')
        spaces = db.execute('SELECT count(*) FROM spaces WHERE org=?',(org,)).fetchone()[0]
        docs = db.execute('SELECT count(*) FROM documents d JOIN spaces s ON d.space=s.id WHERE s.org=?',(org,)).fetchone()[0]
        files = db.execute('SELECT count(*),coalesce(sum(f.size),0) FROM files f JOIN documents d ON f.document=d.id JOIN spaces s ON d.space=s.id WHERE s.org=?',(org,)).fetchone()
        roles = {r['role']:r['n'] for r in db.execute('SELECT role,count(*) n FROM members WHERE org=? GROUP BY role',(org,))}
        index_missing = db.execute('SELECT count(*) FROM documents d JOIN spaces s ON d.space=s.id WHERE s.org=? AND NOT EXISTS(SELECT 1 FROM document_search f WHERE f.id=d.id AND f.space=d.space)',(org,)).fetchone()[0]
        index_orphan = db.execute('SELECT count(*) FROM document_search f JOIN spaces s ON s.id=f.space WHERE s.org=? AND NOT EXISTS(SELECT 1 FROM documents d WHERE d.id=f.id AND d.space=f.space)',(org,)).fetchone()[0]
        bad_files = db.execute('SELECT count(*) FROM files f JOIN documents d ON f.document=d.id JOIN spaces s ON d.space=s.id WHERE s.org=? AND f.size!=length(f.content)',(org,)).fetchone()[0]
        from .team_index import health as passage_health
        passages = passage_health(db,org)
        last = db.execute("SELECT created FROM audit WHERE org=? AND action='backup.export' ORDER BY seq DESC LIMIT 1",(org,)).fetchone()
        activities = {r['action']:r['n'] for r in db.execute('SELECT action,count(*) n FROM audit WHERE org=? AND created>=? GROUP BY action',(org,(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()))}
    rows=[]; telemetry_available=True
    path = runtime_paths.ROOT_DATA_DIR/'team-observations.sqlite3'
    if path.exists():
        try:
            with readonly(path) as db:
                db.row_factory=sqlite3.Row
                rows=[dict(r) for r in db.execute('SELECT route,method,status,duration_ms,created,trace FROM observations WHERE org=? AND created>=? ORDER BY seq DESC LIMIT 5000',(org,(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()))]
        except (sqlite3.Error,OSError):
            telemetry_available=False
    durations=sorted(r['duration_ms'] for r in rows)
    percentile=lambda p:durations[max(0,math.ceil(len(durations)*p)-1)] if durations else None
    server_errors=sum(r['status']>=500 for r in rows)
    from . import team_semantic
    return {'schema_version':1,'app_version':VERSION,'scope':'current_organization','organization_id':org,
            'retrieval':{'local_cross_script_configured':team_semantic.available(),
                         'local_model':team_semantic.MODEL_ID,'remote_model_requests':False},
            'generated_at':teams.now(),'counts':{'spaces':spaces,'documents':docs,'files':files[0],'file_bytes':files[1],'roles':roles},
            'integrity':{'index_missing':index_missing,'index_orphans':index_orphan,'file_size_mismatches':bad_files,
                         **passages,'healthy':not(index_missing or index_orphan or bad_files or any(passages.values())),'level':'metadata_only'},
            'last_backup_prepared_at':last[0] if last else None,'activity_24h':activities,
            'requests':{'window':'24h, latest 5000 retained samples','available':telemetry_available,'samples':len(rows),'server_errors':server_errors,
                        'client_errors':sum(400<=r['status']<500 for r in rows),
                        'server_error_ratio':server_errors/len(rows) if rows else None,
                        'p50_ms':percentile(.5),'p95_ms':percentile(.95),'includes_response_transfer':True},
            'recent_requests':rows[:30],
            'privacy':'No document text, titles, filenames, usernames, passwords, keys, file paths, request bodies or query strings.'}


def export_diagnostics(org):
    value=snapshot(org)
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('team-diagnostics.json',json.dumps(value,ensure_ascii=False,indent=2))
        archive.writestr('README.txt','Organization metadata only. No raw logs or content. Review before sharing.\n')
    return output.getvalue()

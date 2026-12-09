"""Local, account-scoped diagnostics. Whitelisted metadata only, never raw logs."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from time import perf_counter
from uuid import uuid4
import io
import json
import re
import zipfile
import asyncio
import math

from .runtime_paths import ROOT_DATA_DIR, account_id
from .version import VERSION

trace_id = ContextVar('diagnostic_trace_id', default='')
_lock = RLock()
MAX_BYTES = 512 * 1024
MAX_FILES = 3
MAX_ROWS = 1000
_HEX = re.compile(r'^[a-f0-9]{32}$')


def _directory(identity=None):
    identity = account_id.get() if identity is None else identity
    if not _HEX.fullmatch(identity or ''):
        return None
    return Path(ROOT_DATA_DIR) / 'profiles' / identity / 'diagnostics'


def error_code(exc):
    import httpx
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)): return 'TIMEOUT'
    if isinstance(exc, (ConnectionError, httpx.ConnectError, httpx.ProxyError)): return 'CONNECTION_ERROR'
    if isinstance(exc, httpx.HTTPStatusError): return 'UPSTREAM_HTTP_ERROR'
    if isinstance(exc, ValueError): return 'VALIDATION_ERROR'
    return 'INTERNAL_ERROR'


def record(operation, *, status='ok', duration_ms=0, error='', identity=None, route='', method='', http_status=0, task_id='', tool='', stage='', task_state=''):
    """No arbitrary fields/messages: callers cannot accidentally attach bodies or keys."""
    directory = _directory(identity)
    if directory is None: return
    row = {'time': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'version': VERSION,
           'trace_id': trace_id.get() if _HEX.fullmatch(trace_id.get()) else '',
           'operation': operation if operation in {'http.request','agent.tool','model.request','ppt.stage','task.state'} else 'other',
           'status': status if status in {'ok','error','cancelled'} else 'error',
           'duration_ms': round(max(0, min(float(duration_ms), 86400000)), 2)}
    if error in {'TIMEOUT','CONNECTION_ERROR','UPSTREAM_HTTP_ERROR','VALIDATION_ERROR','INTERNAL_ERROR','HTTP_ERROR'}: row['error_code'] = error
    # Only declared router templates are supplied by the middleware; never a URL.
    if route.startswith('/api/') and len(route)<160 and '?' not in route: row['route'] = route
    if method in {'GET','POST','PUT','PATCH','DELETE','HEAD','OPTIONS'}: row['method'] = method
    if 100 <= http_status <= 599: row['http_status'] = http_status
    if _HEX.fullmatch(task_id or '') or re.fullmatch(r'ppt-\d{8}-\d{6}-[a-f0-9]{4,16}',task_id or ''): row['task_id'] = task_id
    if stage in {'extract','digest','content','art','write','render','qa','done','failed'}: row['stage'] = stage
    if task_state in {'created','running','waiting_approval','waiting_input','completed','failed','paused','interrupted','cancelled'}: row['task_state'] = task_state
    # Built-in tool names only. Skill/user-provided labels are not diagnostic fields.
    if tool in {'search_memory','search_knowledge','list_todos','create_todo','update_todo','delete_todo','complete_todo','write_memory','remember_fact','web_search','read_webpage','parse_document','create_document','generate_ppt','commit_resume'}: row['tool'] = tool
    try:
        with _lock:
            directory.mkdir(parents=True,exist_ok=True)
            path=directory/'events.jsonl'
            if path.exists() and path.stat().st_size>=MAX_BYTES:
                (directory/f'events.{MAX_FILES-1}.jsonl').unlink(missing_ok=True)
                for index in range(MAX_FILES-2,0,-1):
                    source=directory/f'events.{index}.jsonl'
                    if source.exists(): source.replace(directory/f'events.{index+1}.jsonl')
                path.replace(directory/'events.1.jsonl')
            with path.open('a',encoding='utf-8') as stream: stream.write(json.dumps(row,ensure_ascii=True)+'\n')
    except OSError:
        # Disk-full / permissions must never break the user operation.
        pass


@contextmanager
def span(operation, **fields):
    token = trace_id.set(trace_id.get() or uuid4().hex)
    start=perf_counter()
    outcome = {}
    try:
        yield outcome
    except BaseException as exc:
        record(operation,status='cancelled' if isinstance(exc, asyncio.CancelledError) else 'error',duration_ms=(perf_counter()-start)*1000,error=error_code(exc),**fields)
        raise
    else: record(operation,duration_ms=(perf_counter()-start)*1000,**fields,**outcome)
    finally: trace_id.reset(token)


def snapshot():
    directory=_directory(); rows=[]
    with _lock:
        if directory:
            for index in range(MAX_FILES-1,-1,-1):
                path=directory/('events.jsonl' if index==0 else f'events.{index}.jsonl')
                if not path.exists(): continue
                for line in path.read_text(encoding='utf-8',errors='replace').splitlines():
                    try: row=json.loads(line)
                    except ValueError: continue
                    # Files are app-owned, but only documented fields are exported.
                    if isinstance(row,dict): rows.append({k:v for k,v in row.items() if k in {'time','version','trace_id','operation','status','duration_ms','error_code','route','method','http_status','task_id','tool','stage','task_state'}})
    rows=rows[-MAX_ROWS:]
    timings=sorted(r['duration_ms'] for r in rows if isinstance(r.get('duration_ms'),(int,float)) and r.get('operation')=='http.request')
    return {'schema_version':1,'app_version':VERSION,'scope':'current_account','window':'latest_1000_events',
            'privacy':'No chat text, files, credentials, URLs, user names or raw exception messages.',
            'summary':{'events':len(rows),'errors':sum(r.get('status')=='error' for r in rows),
                       'http_p95_ms':timings[max(0,math.ceil(len(timings)*.95)-1)] if timings else None},'events':rows}


def export_zip():
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('diagnostics.json',json.dumps(snapshot(),ensure_ascii=False,indent=2))
        archive.writestr('README.txt','Local metadata only. No raw logs, conversations, keys or uploaded documents. Review before sharing.\n')
    return output.getvalue()


class DiagnosticMiddleware:
    def __init__(self,app): self.app=app

    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or not scope.get('path','').startswith('/api/'):
            return await self.app(scope,receive,send)
        token=trace_id.set(uuid4().hex); start=perf_counter(); status=500; failure=''; started=False
        async def wrapped(message):
            nonlocal status, started
            if message['type']=='http.response.start':
                status=message['status']
                started=True
                message={**message,'headers':[*(h for h in message.get('headers',[]) if h[0].lower()!=b'x-request-id'),(b'x-request-id',trace_id.get().encode())]}
            await send(message)
        try: await self.app(scope,receive,wrapped)
        except Exception as exc:
            failure=error_code(exc)
            if started: raise
            from starlette.responses import JSONResponse
            await JSONResponse({'detail':'请求执行失败，请在设置中导出运行诊断。','request_id':trace_id.get()},500)(scope,receive,wrapped)
        finally:
            route=getattr(scope.get('route'),'path','')
            # Streaming SSE lifetime is not request latency; diagnostic reads don't self-count.
            if route and route!='/api/events' and not route.startswith('/api/diagnostics'):
                record('http.request',identity=scope.get('pm_account_id',''),status='error' if status>=400 or failure else 'ok',duration_ms=(perf_counter()-start)*1000,error=failure or ('HTTP_ERROR' if status>=400 else ''),route=route,method=scope.get('method',''),http_status=status)
            trace_id.reset(token)

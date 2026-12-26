"""Account-local derived catalogue. The original stores remain authoritative.

An ID identifies one locator; revisions track filesystem changes. Names alone
never deduplicate files. Every read/download rechecks the original permission.
"""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
from uuid import uuid4

from .runtime_paths import DATA_DIR


@contextmanager
def connection():
    root = DATA_DIR / 'files'
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root/'resources.sqlite3', timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA synchronous=FULL')
    if db.execute('PRAGMA user_version').fetchone()[0] > 1:
        db.close()
        raise ValueError('文件目录版本较新，请使用新版程序')
    db.execute('CREATE TABLE IF NOT EXISTS resources (id TEXT PRIMARY KEY, kind TEXT NOT NULL, locator TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(kind,locator))')
    db.execute('CREATE TABLE IF NOT EXISTS revisions (id TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(id,version))')
    db.execute('PRAGMA user_version=1')
    try:
        with db:
            yield db
    finally:
        db.close()


def register(kind, locator, path, filename=None, *, sha256=None):
    """Internal API; callers must have already resolved an authorized source."""
    path = Path(path)
    stat = path.stat()
    if not path.is_file():
        raise ValueError('只能登记真实文件')
    from .file_metadata import display_name
    filename=display_name(kind,locator,filename or path.name)
    snapshot = {'size':stat.st_size, 'mtime_ns':stat.st_mtime_ns,
                'filename':filename or path.name}
    if kind=='attachment':
        from .api.attachments import ATTACH_DIR
        snapshot['location']=path.resolve().relative_to(ATTACH_DIR.resolve()).as_posix()
    with connection() as db:
        # Serialize concurrent first registration and revision updates.
        db.execute('BEGIN IMMEDIATE')
        old = db.execute('SELECT body FROM resources WHERE kind=? AND locator=?', (kind,locator)).fetchone()
        row = json.loads(old['body']) if old else {'id':uuid4().hex, 'kind':kind, 'locator':locator, 'version':0}
        if 'created_at' not in row:
            first=db.execute('SELECT body FROM revisions WHERE id=? ORDER BY version LIMIT 1',(row['id'],)).fetchone()
            row['created_at']=json.loads(first['body']).get('recorded_at',int(time.time()*1000)) if first else int(time.time()*1000)
        changed = any(row.get(k) != v for k,v in snapshot.items())
        if old and not changed and (not sha256 or row.get('sha256')==sha256):
            return row
        if changed:
            row.update(snapshot, version=row['version']+1, recorded_at=int(time.time()*1000), sha256=None)
        if sha256:
            row['sha256'] = sha256
        body = json.dumps(row, ensure_ascii=False)
        db.execute('INSERT INTO resources VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',
                   (row['id'],kind,locator,body))
        db.execute('INSERT INTO revisions VALUES (?,?,?) ON CONFLICT(id,version) DO UPDATE SET body=excluded.body',
                   (row['id'],row['version'],body))
    return row


def get(identity):
    if not re.fullmatch(r'[a-f0-9]{32}', identity):
        raise ValueError('文件编号无效')
    with connection() as db:
        row = db.execute('SELECT body FROM resources WHERE id=?',(identity,)).fetchone()
    if not row:
        raise ValueError('文件未登记或不属于当前账号')
    return json.loads(row['body'])


def resolve(row):
    """Do not use a stored path as an access grant."""
    from . import general_tools, server_mode
    from .api import attachments
    kind, locator = row['kind'], row['locator']
    if kind == 'attachment':
        path = attachments.ATTACH_DIR / row['location'] if row.get('location') else attachments.find_file(locator)
        if path is None:
            raise FileNotFoundError('原附件已删除')
        if not path.resolve().is_relative_to(attachments.ATTACH_DIR.resolve()) or not path.name.startswith(locator+'_'):
            raise ValueError('附件路径无效')
    elif kind == 'local':
        server_mode.local_only()
        path = general_tools.safe_path(locator)
    elif kind in ('output','resume'):
        from . import agent_store, conversation_agent, skills
        identity, name = locator.split('/',1)
        task = agent_store.TaskStore().get(identity)
        if not task or task.get('kind') != 'conversation':
            raise ValueError('文件所属对话不存在')
        server_mode.task_access(task)
        if kind == 'output':
            path = general_tools.safe_path(str(general_tools.workspace(task)/name),task)
        else:
            if name not in task.get('files',[]) or not re.fullmatch(r'resume\.(docx|pdf)',name):
                raise ValueError('简历文件不可用')
            path = skills.safe_path(conversation_agent.artifact_dir(task),name)
    elif kind == 'ppt':
        from .plugins import available
        if not available('ppt'):
            raise ValueError('请先启用学术 PPT')
        from .api import ppt
        path = ppt._pres_dir(locator)/'deck.pptx'
        if not path.resolve().is_relative_to(ppt._ppt_root().resolve()):
            raise ValueError('作品路径无效')
    else:
        raise ValueError('不支持的文件来源')
    if not path.is_file():
        raise FileNotFoundError('原文件已删除或移动')
    return path


def status(row):
    try:
        path = resolve(row)
        stat = path.stat()
        return 'available' if stat.st_size == row['size'] and stat.st_mtime_ns == row['mtime_ns'] else 'changed'
    except FileNotFoundError:
        return 'missing'
    except Exception as exc:
        # Access failures, including LAN restrictions, must never expose a path.
        from fastapi import HTTPException
        if isinstance(exc,(ValueError,OSError,HTTPException)):
            return 'unavailable'
        raise


def public(row):
    state = status(row)
    from . import file_metadata
    try:
        metadata=file_metadata.current(row) if state=='available' else {}
    except (ValueError,OSError):
        metadata={}
    image=metadata.get('is_image',False)
    return {key:row[key] for key in ('id','kind','version','filename','size','recorded_at','sha256')} | {
        'resource_id':row['id'], 'status':state,
        'created_at':row.get('created_at',row['recorded_at']),
        'is_image':image,'captured_at':metadata.get('captured_at'),
        'date_source':'exif' if metadata.get('captured_at') else None,
        'description':str(metadata.get('visual_description') or metadata.get('title') or '')[:500],
        'description_source':metadata.get('description_source'),
        'aliases':metadata.get('aliases',[]),
        'naming':file_metadata.naming(row,metadata) if state=='available' else None,
        'thumbnail':f'/api/file-resources/{row["id"]}/thumbnail?version={row["version"]}' if image and state=='available' else None,
        'download':f'/api/file-resources/{row["id"]}/download?version={row["version"]}' if state == 'available' else None}


def register_attachment(identity, *, sha256=None, path=None):
    from .api.attachments import find_file, download_name, ATTACH_DIR
    path = Path(path) if path is not None else find_file(identity)
    if path is None or not path.resolve().is_relative_to(ATTACH_DIR.resolve()) or not path.name.startswith(identity+'_'):
        raise ValueError('附件不存在或路径无效')
    return register('attachment',identity,path,download_name(identity,path),sha256=sha256)


def register_path(task, raw):
    from . import general_tools
    path = general_tools.safe_path(str(raw),task)
    base = general_tools.workspace(task).resolve()
    if path.is_relative_to(base):
        return register('output',task['id']+'/'+path.relative_to(base).as_posix(),path)
    return register('local',str(path),path)


def listing(query='', offset=0, limit=30):
    with connection() as db:
        # The result set is bounded; filesystem checks happen outside the lock.
        rows = [json.loads(row['body']) for row in db.execute('SELECT body FROM resources ORDER BY rowid DESC')]
    matching = [row for row in rows if query.casefold() in row['filename'].casefold()]
    return {'items':[public(row) for row in matching[offset:offset+limit]], 'total':len(matching),
            'next_offset':offset+limit if offset+limit < len(matching) else None,
            'coverage':'已登记的当前账号文件；不会扫描未授权目录'}


def fingerprint(identity):
    row = get(identity)
    if status(row) != 'available':
        raise ValueError('文件已变化或不可用，请重新查找后核对')
    path = resolve(row)
    before = path.stat()
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream,'sha256').hexdigest()
    after = path.stat()
    if (before.st_size,before.st_mtime_ns) != (after.st_size,after.st_mtime_ns):
        raise ValueError('核对期间文件发生变化，请重试')
    row = register(row['kind'],row['locator'],path,row['filename'],sha256=digest)
    with connection() as db:
        others = [json.loads(r['body']) for r in db.execute('SELECT body FROM resources WHERE id != ?',(identity,))]
    return {'file':public(row), 'duplicates':[public(r) for r in others if r.get('sha256') == digest and status(r) == 'available'],
            'note':'仅与已核对哈希的文件比较；内容一致不代表用途相同，不会自动删除或合并'}


def refresh_attachments(*, attachments_only=False):
    from .api.attachments import ATTACH_DIR
    count = 0
    skipped = 0
    if ATTACH_DIR.exists():
        for path in ATTACH_DIR.rglob('*_*'):
            if path.is_file() and re.fullmatch(r'[a-f0-9]{16,32}',path.name.split('_',1)[0]):
                try:
                    register_attachment(path.name.split('_',1)[0],path=path); count += 1
                except (ValueError,OSError):
                    skipped += 1
    from .plugins import available
    if attachments_only or not available('ppt'):
        return {'indexed':count, 'presentations':0, 'skipped':skipped, 'scope':'当前账号已上传的附件'}
    from .api import ppt
    presentations = 0
    root = ppt._ppt_root()
    if root.exists():
        for folder in root.iterdir():
            if re.fullmatch(r'[0-9a-z-]{8,40}',folder.name) and folder.is_dir() and (folder/'deck.pptx').is_file():
                title=ppt._read_json(folder/'meta.json').get('title') or ppt._read_json(folder/'outline.json').get('title')
                register('ppt',folder.name,folder/'deck.pptx',ppt._ppt_download_name(title)); presentations += 1
    return {'indexed':count, 'presentations':presentations, 'skipped':skipped,
            'scope':'当前账号的已上传附件与落盘PPT；对话输出、本地文件在使用时登记，不扫描磁盘其他目录'}


def history(identity):
    get(identity)
    with connection() as db:
        rows = [json.loads(r['body']) for r in db.execute('SELECT body FROM revisions WHERE id=? ORDER BY version DESC',(identity,))]
    return [{k:row[k] for k in ('version','filename','size','recorded_at','sha256')} for row in rows]

"""Explicit, read-only-source migration of pre-account local data."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import accounts
from ..runtime_paths import ROOT_DATA_DIR, DATA_DIR, account_id
from .backup import MEMORY_FILES, VALID_CATEGORIES, _import_entries

router = APIRouter(prefix='/backup/legacy')
CATEGORY_NAMES = {'memory':'记忆与对话', 'todos':'待办', 'resumes':'简历与模板',
                  'presentations':'论文与PPT', 'llm_key':'模型配置', 'embedding':'Embedding配置'}


class SourceRequest(BaseModel):
    source: str


class MigrationRequest(SourceRequest):
    source_token: str
    target_account_id: str
    password: str = Field(repr=False)
    categories: list[str]


def _source(value):
    path = Path(value.strip()).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise HTTPException(400, '请填写存在的旧版数据目录绝对路径')
    path = path.resolve()
    if any(part.lower() == 'profiles' for part in path.parts):
        raise HTTPException(400, '此入口只迁移未绑定的旧数据，账号数据请使用备份恢复')
    _check_claim(path)
    return path


def _claim_key(path):
    return hashlib.sha256(os.path.normcase(str(path.resolve())).encode()).hexdigest()


def _check_claim(path):
    with accounts.LOCK:
        owner = accounts._read('legacy-claims.json').get(_claim_key(path))
        if owner and owner != account_id.get():
            raise HTTPException(403, '此旧目录已归入其他本机账号，请切换到所属账号')


def _claim(path):
    with accounts.LOCK:
        _check_claim(path)
        claims = accounts._read('legacy-claims.json')
        claims[_claim_key(path)] = account_id.get()
        accounts._write('legacy-claims.json',claims)


def _regular(path, root):
    if not path.resolve().is_relative_to(root.resolve()):
        raise HTTPException(400, '旧数据目录包含指向外部的链接，请改用原始目录')
    for item in (path, *path.parents):
        if item == root.parent:
            break
        if getattr(item.lstat(), 'st_file_attributes', 0) & 0x400 or item.is_symlink():
            raise HTTPException(400, '迁移目录不能包含文件链接或目录链接')
    return path.is_file()


def _files(root):
    names = [*MEMORY_FILES, 'settings.json', 'working-cursors.json', 'todos.json', 'resume_data.json']
    files = [root / name for name in names if (root / name).exists() and _regular(root / name, root)]
    for name in ('attachments', 'resumes', 'resume_templates', 'presentations'):
        folder = root / name
        if not folder.exists():
            continue
        _regular(folder, root)
        for path in folder.rglob('*'):
            if not _regular(path, root):
                continue
            rel = path.relative_to(folder)
            if name == 'resumes' and (len(rel.parts) != 1 or path.suffix != '.json'):
                continue
            if name == 'presentations' and rel.parts[0].startswith('_') and rel.parts[0] != '_uploads':
                continue
            files.append(path)
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def _fingerprint(root, files):
    payload = [(p.relative_to(root).as_posix(), p.stat().st_size, p.stat().st_mtime_ns) for p in files]
    return hashlib.sha256(json.dumps([str(root), payload]).encode()).hexdigest()


def _json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise HTTPException(400, '旧数据文件无法读取：' + path.name) from exc


def _records(path):
    if not path.exists():
        return []
    try:
        return [json.loads(line) for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    except (OSError, ValueError) as exc:
        raise HTTPException(400, '旧记忆文件无法读取：' + path.name) from exc


def _preview(root):
    files = _files(root)
    settings = _json(root/'settings.json') if (root/'settings.json').exists() else {}
    todos = _json(root/'todos.json') if (root/'todos.json').exists() else []
    if not isinstance(settings,dict) or not isinstance(todos,list):
        raise HTTPException(400, '旧版设置或待办数据格式错误')
    counts = {key:0 for key in VALID_CATEGORIES}
    counts['memory'] = sum(len(_records(root/name)) for name in MEMORY_FILES[:3])
    counts['todos'] = len(todos)
    counts['resumes'] = sum(p.parent == root/'resumes' and p.suffix == '.json' for p in files)
    counts['resumes'] += int((root/'resume_data.json').exists())
    counts['llm_key'] = sum(bool(settings.get(key)) for key in ('llm','vision','image_gen','memory'))
    counts['embedding'] = int(bool(settings.get('embedding')))
    counts['presentations'] = len({p.relative_to(root/'presentations').parts[0] for p in files
                                  if p.is_relative_to(root/'presentations') and p.relative_to(root/'presentations').parts[0] != '_uploads'})
    attachments = sum(p.is_relative_to(root/'attachments') for p in files)
    paper_groups = len({p.relative_to(root/'presentations').parts[1] for p in files
        if p.is_relative_to(root/'presentations'/'_uploads') and len(p.relative_to(root/'presentations').parts)>2})
    templates = len({p.relative_to(root/'resume_templates').parts[0] for p in files if p.is_relative_to(root/'resume_templates')})
    available = [key for key in CATEGORY_NAMES if counts[key] or
                 (key == 'presentations' and paper_groups) or (key == 'resumes' and templates) or
                 (key in ('memory','todos') and attachments)]
    return {'source':str(root), 'source_token':_fingerprint(root,files), 'counts':counts,
            'attachments':attachments, 'paper_groups':paper_groups, 'templates':templates,
            'files':len(files), 'bytes':sum(p.stat().st_size for p in files), 'available_categories':available}


@router.get('/sources')
def sources():
    candidates = [(ROOT_DATA_DIR, '当前程序的旧版数据')]
    local = os.environ.get('LOCALAPPDATA')
    if local:
        candidates.append((Path(local)/'PersonalMemory'/'data', '旧PC安装版数据'))
    result, seen = [], set()
    for path, label in candidates:
        if not path.is_dir() or str(path.resolve()) in seen:
            continue
        seen.add(str(path.resolve()))
        try:
            _check_claim(path)
        except HTTPException:
            continue
        info = _preview(path.resolve())
        if info['available_categories']:
            result.append({**info, 'label':label})
    return {'sources':result}


@router.post('/preview')
async def preview(req: SourceRequest):
    return await asyncio.to_thread(_preview, _source(req.source))


class LocalEntries(Mapping):
    def __init__(self, values):
        self.values_map = values
    def __iter__(self):
        return iter(self.values_map)
    def __len__(self):
        return len(self.values_map)
    def __getitem__(self, key):
        value = self.values_map[key]
        return value.read_bytes() if isinstance(value,Path) else value
    def copy_to(self,key,target):
        value = self.values_map[key]
        temp = target.with_name(target.name + '.' + uuid4().hex + '.tmp')
        try:
            if isinstance(value,Path):
                shutil.copyfile(value,temp)
            else:
                temp.write_bytes(value)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)


def _entries(root, cats):
    values = {'manifest.json':json.dumps({'categories':cats}).encode()}
    for path in _files(root):
        rel = path.relative_to(root).as_posix()
        if path.name in [*MEMORY_FILES,'working-cursors.json'] and path.parent == root:
            if 'memory' in cats: values['memory/'+rel] = path
        elif rel.startswith('attachments/') and {'memory','todos'} & set(cats):
            values['memory/'+rel] = path
        elif rel == 'todos.json' and 'todos' in cats:
            values['todos/todos.json'] = path
        elif rel.startswith('resumes/') and 'resumes' in cats:
            values['resumes/'+rel] = path
        elif rel.startswith('resume_templates/') and 'resumes' in cats:
            values['resumes/templates/'+rel[len('resume_templates/'):]] = path
        elif rel.startswith('presentations/') and 'presentations' in cats:
            values[rel] = path
        elif rel == 'resume_data.json' and 'resumes' in cats:
            raw = _json(path)
            rid = 'r-legacy-' + hashlib.sha256(path.read_bytes()).hexdigest()[:12]
            values[f'resumes/resumes/{rid}.json'] = json.dumps({'name':'旧版简历','state':raw},ensure_ascii=False).encode()
    settings = _json(root/'settings.json') if (root/'settings.json').exists() else {}
    for cat, keys in [('llm_key',('llm','vision','image_gen')),('embedding',('embedding',))]:
        for key in keys:
            if cat in cats and key in settings:
                values[f'settings/{key}.json'] = json.dumps(settings[key],ensure_ascii=False).encode()
    return LocalEntries(values), settings


def _validate(root, cats):
    from ..memory.schema import MemoryItem
    from ..todos import TodoItem
    try:
        if 'memory' in cats:
            for name in MEMORY_FILES[:3]:
                for value in _records(root/name): MemoryItem.model_validate(value)
        if 'todos' in cats and (root/'todos.json').exists():
            for value in _json(root/'todos.json'): TodoItem.model_validate(value)
        if 'resumes' in cats:
            for path in (root/'resumes').glob('*.json'):
                if not isinstance(_json(path),dict): raise ValueError('简历格式错误')
            if (root/'resume_data.json').exists() and not isinstance(_json(root/'resume_data.json'),dict):
                raise ValueError('旧简历格式错误')
        if (root/'settings.json').exists() and not isinstance(_json(root/'settings.json'),dict):
            raise ValueError('设置格式错误')
        if 'memory' in cats and (root/'vectors.npy').exists():
            import numpy as np
            vectors = np.load(root/'vectors.npy', allow_pickle=False)
            index = _json(root/'index.json')
            if vectors.ndim != 2 or len(index.get('ids',[])) != vectors.shape[0]:
                raise ValueError('向量与索引不匹配')
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(400, '旧数据格式核对未通过，请先修复或改用完整旧备份') from exc


def _selected_files(source, files, cats):
    result = []
    for path in files:
        rel = path.relative_to(source).as_posix()
        selected = ((path.parent == source and path.name in [*MEMORY_FILES,'working-cursors.json'] and 'memory' in cats)
            or (rel == 'todos.json' and 'todos' in cats)
            or (rel.startswith('attachments/') and {'memory','todos'} & set(cats))
            or (rel.startswith(('resumes/','resume_templates/')) and 'resumes' in cats)
            or (rel == 'resume_data.json' and 'resumes' in cats)
            or (rel.startswith('presentations/') and 'presentations' in cats)
            or (rel == 'settings.json' and {'llm_key','embedding'} & set(cats)))
        if not selected:
            continue
        result.append(path)
    return result


def _stage(source, target, token, cats):
    files = _files(source)
    if _fingerprint(source,files) != token:
        raise HTTPException(409, '旧数据发生变化，请重新预览后再迁移')
    selected = _selected_files(source,files,cats)
    profile = DATA_DIR.path()
    current = _files(profile) if profile.is_dir() else []
    required = sum(p.stat().st_size for p in selected)*2 + sum(p.stat().st_size for p in current) + 16*1048576
    if shutil.disk_usage(target).free < required:
        raise HTTPException(400, f'磁盘空间不足，迁移暂存与安全备份需约{required/1073741824:.2f} GB空闲空间')
    for path in selected:
        dest = target/path.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path,dest)
    if _fingerprint(source,_files(source)) != token:
        raise HTTPException(409, '旧程序仍在写入数据，请等待保存完成后重新预览')
    _validate(target,cats)
    if {'memory','todos'} & set(cats):
        for path in (target/'attachments').rglob('*'):
            current = DATA_DIR/'attachments'/path.relative_to(target/'attachments')
            if path.is_file() and current.exists() and _file_hash(path) != _file_hash(current):
                raise HTTPException(409, '新旧附件存在同名不同内容，请先备份并处理后再迁移')


def _file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1048576),b''): digest.update(chunk)
    return digest.digest()


def _snapshot_target(password):
    root = DATA_DIR.path()
    folder = root/'backups'
    folder.mkdir(parents=True,exist_ok=True)
    output = folder/('before-legacy-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid4().hex[:8] + '.zip')
    from .backup import ExportRequest, _write_export
    try:
        with output.open('wb') as archive:
            _write_export(ExportRequest(categories=list(CATEGORY_NAMES),password=password),archive)
    except Exception:
        output.unlink(missing_ok=True)
        raise
    return output


@router.post('/import')
async def migrate(req: MigrationRequest):
    identity = account_id.get()
    record = accounts.get_account(identity)
    if req.target_account_id != identity or not accounts.verify(record,req.password):
        raise HTTPException(403, '请确认当前目标账号并填写该账号的正确密码')
    cats = list(dict.fromkeys(req.categories))
    if not cats or any(cat not in VALID_CATEGORIES for cat in cats):
        raise HTTPException(400, '请至少选择一类旧数据')
    source = _source(req.source)
    with accounts.LOCK:
        if len(accounts._busy.get(identity,{})) > 1:
            raise HTTPException(409, '请等待其他上传、生成或导出任务完成后再迁移')
        guard = accounts.busy('旧版数据迁移')
        guard.__enter__()
    try:
        ROOT_DATA_DIR.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.legacy-stage-',dir=ROOT_DATA_DIR) as folder:
            stage = Path(folder)
            await asyncio.to_thread(_stage,source,stage,req.source_token,cats)
            entries, settings = _entries(stage,cats)
            safety = await asyncio.to_thread(_snapshot_target,req.password)
            _claim(source)
            result = await _import_entries(entries,cats,'merge',rebuild_vectors=False,preserve_empty_vectors=True)
            if 'llm_key' in cats and isinstance(settings.get('memory'),dict):
                from ..config import config
                config.update({'memory':settings['memory']})
            resume_ids = [key.split('/')[-1][:-5] for key in entries if key.startswith('resumes/resumes/') and key.endswith('.json')]
            result.update({'target_account':record['username'], 'source_retained':True,
                           'safety_backup':str(safety), 'resume_ids':resume_ids})
            return result
    finally:
        guard.__exit__(None,None,None)

"""Project-local Skill packages; imported user code is never executed during import."""
from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import stat
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath

MAX_PACKAGE = 20 * 1024 * 1024
MAX_FILE = 1024 * 1024
NAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}')


def _rename(source, destination):
    """Windows scanners can briefly hold a newly written directory open."""
    for attempt in range(6):
        try:
            return source.rename(destination)
        except OSError as error:
            if os.name != 'nt' or getattr(error, 'winerror', None) not in (5, 32, 33) or attempt == 5:
                raise
            time.sleep(.05 * (attempt + 1))


def root():
    from . import server_mode
    if server_mode.enabled():
        from .runtime_paths import DATA_DIR
        return DATA_DIR.resolve() / 'skills'
    override = os.environ.get('PM_SKILLS_DIR')
    if override:
        return Path(override).absolute()
    return Path(__file__).resolve().parents[1] / '.PsnMory' / 'skills'


def safe_path(base, relative):
    base = Path(base).absolute()
    for ancestor in (base, *base.parents):
        if ancestor.is_symlink() or (ancestor.exists() and getattr(ancestor.stat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('技能包不支持文件链接或目录联接')
    relative = str(relative).replace('\\', '/')
    parts = PurePosixPath(relative).parts
    if not parts or any(p in ('.', '..') or ':' in p or p.endswith((' ', '.')) or
            re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?',p,re.I) for p in parts) or relative.startswith('/'):
        raise ValueError('技能文件路径无效')
    target = base.joinpath(*parts)
    if not target.resolve().is_relative_to(base.resolve()):
        raise ValueError('技能文件必须位于当前技能目录内')
    current = base
    for part in parts:
        current /= part
        if current.is_symlink() or (current.exists() and getattr(current.stat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('技能包不支持文件链接或目录联接')
    return target


def directory(name):
    if not NAME.fullmatch(name):
        raise ValueError('技能名称只支持字母、数字、连字符和下划线，最多64字符')
    return safe_path(root(), name)


def files_at(base):
    files = {}
    if not base.is_dir() or base.is_symlink():
        raise ValueError('技能不存在')
    # Reject directory links before traversing them.
    for folder, folders, names in os.walk(base, followlinks=False):
        for name in folders + names:
            file = Path(folder) / name
            rel = file.relative_to(base).as_posix()
            safe_path(base, rel)
            if file.is_file():
                if file.stat().st_size > MAX_FILE or len(files) >= 200:
                    raise ValueError('技能文件过大或超过200个文件')
                files[rel] = file.read_bytes()
    if sum(map(len, files.values())) > MAX_PACKAGE:
        raise ValueError('技能包超过20MB')
    return files


def digest(files):
    return hashlib.sha256(b''.join(k.encode() + b'\0' + hashlib.sha256(v).digest()
                                  for k, v in sorted(files.items()))).hexdigest()


def describe(name, files):
    try:
        content = files['SKILL.md'].decode('utf-8-sig')
    except (KeyError, UnicodeError):
        raise ValueError('技能需要 UTF-8 编码的 SKILL.md') from None
    if not content.strip() or len(content) > 30000:
        raise ValueError('SKILL.md 不能为空或超过30000字符')
    match = re.search(r'^description:\s*(.+)$', content, re.MULTILINE)
    return {'name': name, 'description': (match.group(1).strip(' "\'') if match else content.splitlines()[0])[:300],
            'instructions': content, 'files': sorted(files), 'revision': digest(files)}


def get(name):
    result = describe(name, files_at(directory(name)))
    result['enabled'] = not (directory(name) / '.disabled').exists()
    return result


def list_skills():
    if not root().exists():
        return []
    result = []
    for path in sorted(root().iterdir()):
        if not path.is_dir() or not NAME.fullmatch(path.name):
            continue
        try:
            result.append(get(path.name))
        except ValueError:
            result.append({'name': path.name, 'description': '技能包无效，请检查 SKILL.md 或文件路径',
                           'enabled': False, 'invalid': True, 'files': [], 'instructions': ''})
    return result


def install(name, files, *, replace=False):
    target = directory(name)
    if target.exists() and not replace:
        raise ValueError('同名技能已存在，请改名或在管理页编辑')
    if len(files) > 200 or sum(map(len, files.values())) > MAX_PACKAGE:
        raise ValueError('技能包过大')
    if len({key.casefold() for key in files})!=len(files):
        raise ValueError('技能文件名不能仅大小写不同')
    for relative, data in files.items():
        safe_path(target, relative)
        if len(data) > MAX_FILE:
            raise ValueError('单个技能文件不得超过1MB')
    describe(name, files)
    root().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.skill-stage-', dir=root()) as staging:
        stage = Path(staging) / name
        stage.mkdir()
        for relative, data in files.items():
            path = safe_path(stage, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if target.exists():
            previous = Path(staging) / 'previous'
            _rename(target, previous)
            try:
                _rename(stage, target)
            except Exception:
                _rename(previous, target)
                raise
        else:
            _rename(stage, target)
    return get(name)


def unzip(raw):
    result = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = [i for i in archive.infolist() if not i.is_dir()]
        if len(entries) > 200 or sum(i.file_size for i in entries) > MAX_PACKAGE:
            raise ValueError('技能压缩包过大')
        prefixes = [i.filename[:-len('SKILL.md')] for i in entries if i.filename.endswith('SKILL.md')]
        if len(prefixes) != 1:
            raise ValueError('请一次导入一个含 SKILL.md 的技能包')
        prefix = prefixes[0]
        for info in entries:
            safe_path(Path('skill-validation').resolve(), info.filename)
            if stat.S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1:
                raise ValueError('技能压缩包不支持链接或加密文件')
            if not info.filename.startswith(prefix):
                raise ValueError('所有文件必须位于同一技能目录')
            key = info.filename[len(prefix):]
            if key in result or info.file_size > MAX_FILE:
                raise ValueError('技能文件重复或过大')
            result[key] = archive.read(info)
    return result


def snapshot(name, destination):
    value = get(name)
    if not value['enabled']:
        raise ValueError('技能已停用')
    files = files_at(directory(name))
    safe_path(destination,'SKILL.md')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.snapshot-',dir=destination.parent) as temporary:
        stage=Path(temporary)/'new';stage.mkdir()
        for relative, raw in files.items():
            path = safe_path(stage, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        previous=Path(temporary)/'previous'
        if destination.exists():_rename(destination, previous)
        try:
            _rename(stage, destination)
        except Exception:
            if previous.exists():_rename(previous, destination)
            raise
    return describe(name, files)


def delete(name):
    target = directory(name)
    # Resolve and check the complete recursive deletion target inside this store.
    if target.resolve().parent != root().resolve() or not target.is_dir():
        raise ValueError('技能不存在或目录无效')
    shutil.rmtree(target)

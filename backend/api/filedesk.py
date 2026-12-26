"""Read-only inventory of existing account attachments, plus explicit content checks."""
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .. import file_metadata as meta, file_resources as files
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/filedesk')


class Empty(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Check(Empty):
    version: int = Field(ge=1)


def inventory(query='', group='all', order='recent', offset=0, limit=30, counts_only=False):
    with files.connection() as db:
        rows = [json.loads(r[0]) for r in db.execute(
            "SELECT body FROM resources WHERE kind='attachment' ORDER BY rowid DESC")]
    # Resolve only once per attachment during the scan. Downloads recheck the live version.
    available = []
    for row in rows:
        try:
            path = files.resolve(row)
            stat = path.stat()
            if (stat.st_size, stat.st_mtime_ns) == (row['size'], row['mtime_ns']):
                available.append((row, path))
        except (ValueError, OSError, HTTPException):
            continue
    hashes = Counter(r['sha256'] for r, _ in available if r.get('sha256'))
    names = Counter(r['filename'].casefold() for r, _ in available)
    totals = dict(all=len(available), duplicates=0, unverified=0, names=0, rename=0, images=0,
                  groups=sum(n > 1 for n in hashes.values()), skipped=len(rows)-len(available))
    matches = []
    terms = query.lower().split()
    for r, path in available:
        try:
            data = meta.current(r, path)
        except (ValueError, OSError):
            totals['skipped'] += 1
            totals['all'] -= 1
            continue
        digest = r.get('sha256')
        name = r['filename']
        naming = meta.naming(r, data)
        flags = dict(duplicates=bool(digest and hashes[digest] > 1), unverified=not digest,
                     names=names[name.casefold()] > 1, rename=naming['needs_review'],
                     images=bool(data.get('is_image') or Path(name).suffix.lower() in meta.IMAGE_SUFFIXES))
        for key, flag in flags.items():
            totals[key] += int(flag)
        if counts_only or (group != 'all' and not flags[group]):
            continue
        if terms:
            search = ' '.join([name, *data.get('aliases', []), *data.get('tags', []),
                               *(data.get(k, '') for k in ('title', 'text', 'visible_text', 'visual_description'))]).lower()
            if not all(t in search for t in terms):
                continue
        matches.append((r, flags))
    if counts_only:
        return totals
    if group == 'duplicates':
        matches.sort(key=lambda pair: pair[0]['sha256'])
    elif group == 'names':
        matches.sort(key=lambda pair: pair[0]['filename'].casefold())
    else:
        key = 'size' if order == 'size' else 'created_at'
        matches.sort(key=lambda pair: pair[0].get(key, 0), reverse=True)
    items = []
    for row, flags in matches[offset:offset+limit]:
        public = files.public(row)
        if public['status'] != 'available':
            continue
        items.append(dict(**public, flags=flags, copies=hashes[row.get('sha256')],
                          suffix=Path(row['filename']).suffix))
    return dict(items=items, total=len(matches), totals=totals, offset=offset)


@router.get('')
def listing(q: str = Query('', max_length=120),
            group: Literal['all','duplicates','unverified','names','rename','images']='all',
            order: Literal['recent','size']='recent', offset: int=Query(0, ge=0), limit: int=Query(30, ge=1, le=60)):
    return inventory(q, group, order, offset, limit)


@router.post('/refresh')
def refresh():
    return files.refresh_attachments(attachments_only=True)


@router.post('/{identity}/check')
def check(identity: str, req: Check):
    # Authorize the original and verify the revision again after reading it.
    try:
        with meta.LOCK.instance():
            row = files.get(identity)
            if row['kind'] != 'attachment' or row['version'] != req.version or files.status(row) != 'available':
                raise ValueError()
            path = files.resolve(row)
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            if files.get(identity)['version'] != req.version or files.status(row) != 'available':
                raise ValueError()
            files.register('attachment', row['locator'], path, row['filename'], sha256=digest)
    except (OSError, ValueError):
        raise HTTPException(409, '附件已变化或无法读取，请刷新后重试') from None
    return {'checked':True}


def register(registry):
    async def read(task, args):
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(inventory, counts_only=True)
    registry.register(ToolSpec('filedesk_counts','仅统计当前账号已登记附件、重复组、待命名与未核对数量',
                               Empty,'read',read))

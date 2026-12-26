"""附件存储与上传接口。

文件实体存 backend/data/attachments/{YYYY-MM}/{file_id}_{safe_filename}，
无独立索引表：file_id 编码进文件名，GET 时按前缀查找（个人规模足够）。
"""
from __future__ import annotations

import logging
import json
import mimetypes
import os
import re
import uuid
import hashlib
import sqlite3
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..events.bus import bus
from ..memory.schema import Attachment, MAX_ATTACHMENTS
from ..runtime_paths import DATA_DIR


log = logging.getLogger(__name__)
router = APIRouter()

from ..runtime_paths import AccountPath
ATTACH_DIR = AccountPath("attachments")

UPLOAD_CHUNK_SIZE = 1024 * 1024
SAFE_NAME_RE = re.compile(r"[^\w.\-\u4e00-\u9fff]+", re.UNICODE)


def _safe_filename(name: str) -> str:
    name = (name or "file").strip()
    name = SAFE_NAME_RE.sub("_", name)
    suffix = Path(name).suffix
    if len(name)>80 and 0<len(suffix)<20:
        return name[:80-len(suffix)] + suffix
    return name[:80] or "file"


def find_file(file_id: str) -> Path | None:
    """按 file_id 前缀在附件目录中查找实体文件。"""
    if not re.fullmatch(r"[a-f0-9]{8,32}", file_id):
        return None
    if ATTACH_DIR.exists():
        for p in ATTACH_DIR.rglob(f"{file_id}_*"):
            if p.is_file():
                return p
    return None


def save_upload(filename: str, content_type: str, data: bytes) -> dict:
    """保存一份上传文件到附件目录，返回 Attachment 元数据 dict。

    供已有字节数据的调用方使用；大文件请求应走 save_upload_stream()。
    """
    if not data:
        raise HTTPException(400, "空文件")
    file_id, target, display_name = _upload_target(filename)
    from ..persistence.core_store import atomic_bytes
    atomic_bytes(target, data)
    return _upload_metadata(file_id, target, display_name, content_type, len(data), hashlib.sha256(data).hexdigest())


def _upload_target(filename: str) -> tuple[str, Path, str]:
    file_id = uuid.uuid4().hex[:16]
    month = datetime.now().strftime("%Y-%m")
    target_dir = ATTACH_DIR / month
    target_dir.mkdir(parents=True, exist_ok=True)
    display_name = Path((filename or "file").replace("\\", "/")).name or "file"
    fname = _safe_filename(display_name)
    target = target_dir / f"{file_id}_{fname}"
    return file_id, target, display_name


def _upload_metadata(file_id: str, target: Path, display_name: str,
                     content_type: str | None, size: int, sha256: str | None = None) -> dict:
    # Keep the original display name separately from the sanitized disk filename.
    names = ATTACH_DIR / '.names'
    names.mkdir(parents=True, exist_ok=True)
    temp = names / (file_id + '.tmp')
    temp.write_text(json.dumps({'filename': display_name}, ensure_ascii=False), encoding='utf-8')
    temp.replace(names / (file_id + '.json'))
    rel_path = target.relative_to(DATA_DIR).as_posix()
    mime = content_type or mimetypes.guess_type(display_name)[0] or "application/octet-stream"
    from ..file_resources import register_attachment
    resource_fields = {}
    try:
        resource = register_attachment(file_id, sha256=sha256, path=target)
        resource_fields = {'resource_id':resource['id'],'version':resource['version']}
        try:
            from ..file_metadata import index_local,naming
            metadata=index_local(resource)
            resource_fields.update(naming=naming(resource,metadata),is_image=metadata.get('is_image',False),
                                   captured_at=metadata.get('captured_at'))
        except Exception:
            log.warning('local file indexing unavailable; original retained')
    except (sqlite3.Error,OSError,ValueError):
        # The catalogue is derived data. A failed index must not hide an
        # already durable original or make users upload the file again.
        log.warning('file resource catalogue unavailable; attachment retained')
        resource_fields = {'resource_status':'pending'}
    return {
        **resource_fields,
        "file_id": file_id,
        "filename": display_name,
        "path": rel_path,
        "size": size,
        "mime": mime,
    }


async def save_upload_stream(file: UploadFile) -> dict:
    """分块写入原件，不设应用层文件大小上限，也不把整份文件读入内存。"""
    try:
        file_id, target, display_name = _upload_target(file.filename or "file")
        partial = target.with_name(".pm-upload-" + uuid.uuid4().hex + ".part")
        size = 0
        digest = hashlib.sha256()
        try:
            with partial.open("wb") as handle:
                while chunk := await file.read(UPLOAD_CHUNK_SIZE):
                    handle.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            if not size:
                raise HTTPException(400, "空文件")
            os.replace(partial, target)
        finally:
            partial.unlink(missing_ok=True)
        import asyncio
        return await asyncio.to_thread(_upload_metadata,file_id, target, display_name, file.content_type, size, digest.hexdigest())
    except OSError as exc:
        raise HTTPException(507, "本地磁盘空间不足或无法写入文件") from exc


def canonicalize_attachments(attachments: list[Attachment], *, limit: int | None = MAX_ATTACHMENTS) -> list[Attachment]:
    """核对客户端提交的文件 ID，并从磁盘重新生成可信路径和大小。"""
    if limit is not None and len(attachments) > limit:
        raise ValueError(f"每项最多添加 {limit} 个文件")
    seen: set[str] = set()
    result: list[Attachment] = []
    # One account-local scan for a large message instead of one walk per ID.
    lookup = None
    if len(attachments)>MAX_ATTACHMENTS:
        wanted={a.file_id for a in attachments if re.fullmatch(r'[a-f0-9]{8,32}',a.file_id)}
        lookup={}
        for candidate in ATTACH_DIR.rglob('*_*'):
            key=candidate.name.partition('_')[0]
            if key in wanted and candidate.is_file():
                lookup.setdefault(key,candidate)
    for attachment in attachments:
        if attachment.file_id in seen:
            raise ValueError("不能重复添加同一个文件")
        seen.add(attachment.file_id)
        path = lookup.get(attachment.file_id) if lookup is not None else find_file(attachment.file_id)
        if path is None or not path.resolve().is_relative_to(ATTACH_DIR.resolve()):
            raise ValueError(f"附件不存在：{attachment.filename}")
        actual_name = path.name.split("_", 1)[1]
        result.append(Attachment(
            file_id=attachment.file_id,
            filename=download_name(attachment.file_id,path)[:255],
            path=path.relative_to(DATA_DIR).as_posix(),
            size=path.stat().st_size,
            mime=mimetypes.guess_type(actual_name)[0] or "application/octet-stream",
        ))
    return result


@router.post("/attachments/upload")
async def upload_attachment(file: UploadFile):
    """上传一个附件，返回 Attachment 元数据（前端拿到后随记忆条目一起提交）。"""
    meta = await save_upload_stream(file)
    await bus.publish({
        "type": "system.info",
        "memory_type": None,
        "storage_tier": None,
        "summary": f"📎 附件上传 {meta['filename']} ({meta['size'] // 1024}KB)",
        "data": {"file_id": meta["file_id"], "path": meta["path"]},
    })
    return meta


def download_name(file_id: str, path: Path) -> str:
    from ..file_metadata import display_name
    try:
        name = json.loads((ATTACH_DIR / '.names' / (file_id + '.json')).read_text(encoding='utf-8'))['filename']
        if isinstance(name, str) and name.strip():
            return display_name('attachment',file_id,Path(name.replace('\\', '/')).name)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return display_name('attachment',file_id,path.name.split('_', 1)[1])


class AttachmentResolution(BaseModel):
    file_ids: list[str] = Field(max_length=100)


def display_items(items):
    """Resolve renamed labels on read without rewriting historical memory content."""
    from ..file_metadata import display_name
    names={}
    for item in items:
        for attachment in item.get('attachments',[]):
            identity=attachment['file_id']
            if identity not in names:
                names[identity]=display_name('attachment',identity,attachment['filename'])
            attachment['filename']=names[identity]
    return items


@router.post('/attachments/resolve')
def resolve_attachments(req: AttachmentResolution):
    """Resolve only files visible in the authenticated account's attachment store."""
    files = {}
    for file_id in set(req.file_ids):
        path = find_file(file_id)
        if path is not None:
            files[file_id] = {'filename': download_name(file_id, path)}
    return {'files':files}


@router.get("/attachments/{file_id}/name")
def attachment_name(file_id: str):
    from .. import file_resources
    try:
        row=file_resources.register_attachment(file_id)
        return {**file_resources.public(row),'file_id':file_id}
    except (ValueError,OSError):
        raise HTTPException(404,'附件已失效') from None


@router.get("/attachments/{file_id}")
async def download_attachment(file_id: str, inline: bool = False):
    """按 file_id 取回附件（网页内预览 / 下载）。"""
    p = find_file(file_id)
    if p is None:
        raise HTTPException(404, "attachment not found")
    mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    previewable = mime in {"application/pdf", "text/plain"} or (mime.startswith("image/") and mime != "image/svg+xml")
    response = FileResponse(str(p), media_type=mime, filename=download_name(file_id,p))
    if inline and previewable:
        disposition = response.headers.get("content-disposition", "")
        if disposition.startswith("attachment;"):
            response.headers["content-disposition"] = "inline;" + disposition.split(";", 1)[1]
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@router.delete("/attachments/{file_id}")
async def delete_attachment(file_id: str):
    p = find_file(file_id)
    if p is None:
        raise HTTPException(404, "attachment not found")
    # 文件可同时被待办和记忆块引用；有引用时只允许从条目移除关联。
    from ..memory import semantic_memory
    from ..todos import todo_store
    if any(a.file_id == file_id for item in todo_store.list("all") for a in item.attachments):
        raise HTTPException(409, "附件仍被待办引用，请先从待办移除")
    if any(a.file_id == file_id for item in await semantic_memory.list_all() for a in item.attachments):
        raise HTTPException(409, "附件仍被记忆块引用，请先从记忆块移除")
    from ..recycle_bin import held_attachments,live_attachment_ids
    if file_id in live_attachment_ids():
        raise HTTPException(409,'附件仍被记忆或待办引用，请先移除关联')
    if any(a.file_id==file_id for a in held_attachments()):
        raise HTTPException(409,'附件仍由回收站保留，请恢复记录或在回收站永久清理')
    from .. import file_metadata
    with file_metadata.LOCK.instance():
        sidecar=file_metadata._path('attachment',file_id)
        digest=file_metadata.read('attachment',file_id).get('content_sha256')
        p.unlink()
        if not sidecar.parent.is_symlink():sidecar.unlink(missing_ok=True)
        if re.fullmatch('[a-f0-9]{64}',str(digest)) and not file_metadata.PRIVATE_INDEX.is_symlink():
            (file_metadata.PRIVATE_INDEX/('vision-'+digest+'.json')).unlink(missing_ok=True)
    (ATTACH_DIR / '.names' / (file_id + '.json')).unlink(missing_ok=True)
    return {"deleted": True}

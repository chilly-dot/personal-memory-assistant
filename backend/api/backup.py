"""备份与恢复：五类数据（记忆库 / 待办 / 模型 API Key / 嵌入模型 / AI 简历）打包导出与导入。

导出：POST /api/backup/export      body: {categories, password?} → zip 下载
预览：POST /api/backup/preview     multipart(zip, password) → 每类条数
导入：POST /api/backup/import      multipart(zip, password, mode=merge|replace, categories JSON) → 结果

包结构（manifest.json + 分类文件）：
  manifest.json            版本/时间/分类/计数
  memory/*.jsonl           三层记忆数据文件
  memory/vectors.npy + index.json
  memory/attachments/**    记忆与待办共享的附件原件（选 memory 或 todos 都会包含）
  todos/todos.json         待办
  resumes/resume_data.json AI 简历子应用的简历数据
  settings/llm.json        模型 API Key（含 base_url/model/api_key）
  settings/embedding.json  嵌入模型配置
密码：整包加密模式使用 AES（pyzipper）；通用 ZIP 模式仅对模型配置与密钥的内层 ZIP 加密。
"""
from __future__ import annotations

import asyncio
from ..component_registry import RECORD_BACKUPS, BACKUP_OWNERS
import hashlib
import os
import io
import json
import re
import tempfile
import threading
import time
import zipfile
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from ..config import DATA_DIR, config
from ..persistence.jsonl_store import JsonlStore
from ..persistence.core_store import CoreStore
from ..restore_merge import new_rows
from ..todos import todo_store
from ..runtime_paths import account_id, account_scope
from .. import accounts

try:
    import pyzipper
except ImportError:            # pragma: no cover
    pyzipper = None


log = __import__("logging").getLogger(__name__)
router = APIRouter(prefix="/backup")

MEMORY_FILES = [
    "memories.semantic.long.jsonl",
    "memories.episodic.mid.jsonl",
    "memories.working.short.jsonl",
    "vectors.npy",
    "index.json",
    "memory-categories.json",
]
VALID_CATEGORIES = {*BACKUP_OWNERS, "memory", "todos", "llm_key", "embedding", "agents"}
# 已压缩的媒体/压缩包再次 DEFLATE 通常收益很小；ZIP_STORED 仍会使用 AES 加密。
STORED_SUFFIXES = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".mp3", ".aac", ".ogg",
                   ".jpg", ".jpeg", ".png", ".webp", ".zip", ".7z", ".rar", ".gz",
                   ".bz2", ".xz", ".docx", ".xlsx", ".pptx", ".pdf"}


class ExportCancelled(Exception):
    pass


class ExportRequest(BaseModel):
    categories: list[str]
    password: str = Field(default="", repr=False)
    archive_format: Literal["encrypted", "compatible"] = "encrypted"
    account_ids: list[str] = Field(default_factory=list)
    account_passwords: dict[str, str] = Field(default_factory=dict, repr=False)


def _check_password_support(password: str) -> None:
    if password and pyzipper is None:
        raise HTTPException(500, "服务器缺少 pyzipper，无法生成加密包（pip install pyzipper）")


def _open_for_write(buf, password: str):
    if password:
        if pyzipper is None:
            raise HTTPException(500, "服务器缺少 pyzipper")
        zf = pyzipper.AESZipFile(buf, "w", compression=pyzipper.ZIP_DEFLATED,
                                compresslevel=1, encryption=pyzipper.WZ_AES)
        zf.setpassword(password.encode("utf-8"))
        return zf
    return zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1)


def _open_for_read(data: bytes, password: str):
    if pyzipper is not None:
        zf = pyzipper.AESZipFile(io.BytesIO(data), "r")
        if password:
            zf.setpassword(password.encode("utf-8"))
        return zf
    zf = zipfile.ZipFile(io.BytesIO(data), "r")
    if password:
        zf.setpassword(password.encode("utf-8"))
    return zf


def _memory_backup_entries() -> tuple[list[tuple[str, Path | bytes]], dict[str, int]]:
    with CoreStore(DATA_DIR).transaction():
        return _memory_backup_entries_locked()


def _memory_backup_entries_locked() -> tuple[list[tuple[str, Path | bytes]], dict[str, int]]:
    from ..memory import working_memory

    entries: list[tuple[str, Path | bytes]] = []
    per = {}
    for name in MEMORY_FILES[:3]:
        p = DATA_DIR / name
        data = CoreStore(DATA_DIR).export_bytes(".".join(name.split(".")[1:3]))
        if name == "memories.working.short.jsonl":
            # 当前会话在内存中，不能因为没有 JSONL 文件就漏掉。
            records = {item.get("id"): item for item in _parse_jsonl(data)}
            records.update({item.id: item.model_dump() for item in list(working_memory._items)})
            data = b"".join((json.dumps(item, ensure_ascii=False) + "\n").encode("utf-8")
                            for item in records.values())
        entries.append((f"memory/{name}", data))
        per[name] = len(_parse_jsonl(data))
    from ..memory import categories as memory_categories
    memory_categories.catalogue()
    entries.append(('memory/memory-categories.json', CoreStore(DATA_DIR).export_bytes('categories')))
    from ..goals import COLLECTION as GOALS
    from ..routines import TEMPLATES
    entries.append(('memory/goals.json',json.dumps(CoreStore(DATA_DIR).read(GOALS),ensure_ascii=False).encode()))
    entries.append(('memory/routines.json',json.dumps(CoreStore(DATA_DIR).read(TEMPLATES),ensure_ascii=False).encode()))
    from ..mobile_backup import export as mobile_export
    entries.append(('memory/mobile-workspace.json',mobile_export(CoreStore(DATA_DIR))))
    from ..persistence.vector_store import vector_store
    raw, meta = vector_store.export_cache()
    if raw:
        entries.extend([('memory/vectors.npy', raw), ('memory/index.json', meta)])
    cursors = DATA_DIR / 'working-cursors.json'
    if cursors.exists():
        entries.append(('memory/working-cursors.json', cursors))
    return entries, per


def _attachment_files(progress=None) -> list[Path]:
    att = DATA_DIR / "attachments"
    files = []
    if att.exists():
        for p in att.rglob("*"):
            if progress:
                progress(phase="scanning", stage="正在扫描附件", current_file=p.name,
                         scanned_files=len(files))
            if p.is_file() and not p.name.startswith('.pm-'):
                files.append(p)
    return files


# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------
@router.get("/source-info")
async def backup_source_info():
    _, per = _memory_backup_entries()
    rdir = DATA_DIR / "resumes"
    pdir = DATA_DIR / "presentations"
    p_count = 0
    if pdir.exists():
        p_count = sum(1 for c in pdir.iterdir()
                      if c.is_dir() and not c.name.startswith("_") and (c / "meta.json").exists())
    return {"data_dir": str(DATA_DIR), "memory_items": sum(per.values()),
            "semantic": per[MEMORY_FILES[0]], "episodic": per[MEMORY_FILES[1]],
            "working": per[MEMORY_FILES[2]], "todo_items": len(todo_store._read()),
            "resume_saved": any(rdir.glob("*.json")) if rdir.exists() else False,
            "resume_count": len(list(rdir.glob("*.json"))) if rdir.exists() else 0,
            "resume_templates": sum(1 for p in (DATA_DIR / "resume_templates").glob("*")
                                    if p.is_dir()) if (DATA_DIR / "resume_templates").exists() else 0,
            "presentation_count": p_count}


def _career_enabled():
    from ..plugins import available
    return available('career')


def _extension_schema(pid):
    from ..plugins import require
    from importlib import import_module
    if pid not in RECORD_BACKUPS:
        raise ValueError('未知插件')
    require(pid)
    return import_module('backend.api.'+pid).BACKUP


def _extension_rows(pid, raw):
    schema=_extension_schema(pid)
    try:
        values=json.loads(raw)
        # Never synthesize empty tables: replace leaves omitted collections intact.
        if isinstance(values,list) and len(schema)==1:
            values={next(iter(schema)):values}
        if not isinstance(values,dict) or not values or not set(values)<=set(schema):
            raise ValueError()
        if set(values)!=set(schema) and (pid,tuple(values)) not in {
                ('inbox',('inbox_manual',)), ('ledger',('ledger_entries',))}:
            raise ValueError()
        for key,rows in values.items():
            model=schema[key]
            if not isinstance(rows,list) or len(rows)>20000:
                raise ValueError()
            items=[model.model_validate(r,strict=True).model_dump(exclude_unset=True) for r in rows]
            if len({r['id'] for r in items})!=len(rows):
                raise ValueError()
            if any(r.get('status')=='deleted' and not r.get('previous') for r in items):
                raise ValueError()
            values[key]=items
        return values
    except (ValueError,TypeError,AttributeError):
        raise HTTPException(400,'插件备份格式无效') from None


def _require_plugins(categories):
    from ..plugins import require
    for category,pid in BACKUP_OWNERS.items():
        if category in categories:
            require(pid)


def _validate_export(req: ExportRequest) -> list[str]:
    from .. import server_mode
    if server_mode.enabled() and os.getenv('PM_CLOUD_SCHEDULER') == '1':
        if req.archive_format != 'encrypted' or len(req.password.strip()) < 12:
            raise HTTPException(400, '云端只允许整包加密导出，请设置至少 12 位备份密码')
    cats = [c for c in req.categories if c in VALID_CATEGORIES]
    _require_plugins(cats)
    if set(RECORD_BACKUPS).intersection(cats) and (req.archive_format!='encrypted' or not req.password.strip()):
        raise HTTPException(400,'所选插件数据需要密码加密备份，请选择加密格式')
    if not cats:
        raise HTTPException(400, "至少选择一类数据")
    needs_password = bool(account_id.get()) or ("llm_key" in cats) or ("embedding" in cats)
    if needs_password and len(req.password or "") < 4:
        raise HTTPException(400, "包含账号信息或 API Key 的备份必须设置至少 4 位备份密码")
    if account_id.get():
        accounts.authorize_accounts(req.account_ids, req.account_passwords)
    _check_password_support(req.password)
    return cats


def _export_entries(cats: list[str], password: str, archive_format: str = "encrypted", progress=None) -> list[tuple[str, Path | bytes]]:
    manifest = {
        "app": "personal-memory",
        "version": 2 if archive_format == "compatible" else 1,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "categories": cats,
        "encrypted": bool(password) and archive_format == "encrypted",
        "archive_format": archive_format,
        "counts": {},
    }
    entries: list[tuple[str, Path | bytes]] = []
    if progress:
        progress(phase="scanning", stage="正在收集备份数据")
    atts = _attachment_files(progress) if ("memory" in cats or "todos" in cats) else []

    if "memory" in cats:
        memory_entries, per = _memory_backup_entries()
        entries.extend(memory_entries)
        manifest["counts"]["memory"] = {"items": sum(per.values()), "per_file": per,
                                        "attachments": len(atts)}

    if "todos" in cats:
        data = CoreStore(DATA_DIR).export_bytes('todos')
        entries.append(('todos/todos.json', data))
        n = len(json.loads(data))
        manifest["counts"]["todos"] = {"items": n, "attachments": len(atts)}

    if 'todos' in cats or 'memory' in cats:
        from ..recycle_bin import backup_rows
        entries.append(('recycle-bin/records.json',json.dumps(backup_rows(cats),ensure_ascii=False).encode()))

    if 'agents' in cats:
        from ..routines import RUNS
        entries.append(('agents/routine-runs.json',json.dumps(CoreStore(DATA_DIR).read(RUNS),ensure_ascii=False).encode()))

    for pid in RECORD_BACKUPS:
        if pid in cats:
            schema=_extension_schema(pid)
            store=CoreStore(DATA_DIR)
            with store.transaction():
                groups={key:store.read(key) for key in schema}
            entries.append((pid+'/records.json',json.dumps(groups,ensure_ascii=False).encode()))
            manifest['counts'][pid]={'items':sum(map(len,groups.values()))}

    if 'diet' in cats:
        from ..diet_backup import export_bytes
        data, count = export_bytes()
        entries.append(('diet/journal.json', data))
        manifest['counts']['diet'] = {'items': count}

    if "resumes" in cats:
        # 多简历：data/resumes/<id>.json（旧版单文件 resume_data.json 已迁移，不再导出）
        n_resumes = 0
        rdir = DATA_DIR / "resumes"
        if rdir.exists():
            for f in sorted(rdir.glob("*.json")):
                entries.append((f"resumes/resumes/{f.name}", f))
                n_resumes += 1
        tpl_count = 0
        tpl_dir = DATA_DIR / "resume_templates"
        if tpl_dir.exists():
            for sub in sorted(tpl_dir.iterdir()):
                if not sub.is_dir():
                    continue
                for f in sub.iterdir():
                    if f.is_file():
                        entries.append((f"resumes/templates/{sub.name}/{f.name}", f))
                tpl_count += 1
        manifest["counts"]["resumes"] = {"items": n_resumes, "templates": tpl_count}

    if "presentations" in cats:
        # 作品与可复用论文素材组；不备份临时大纲。
        p_root = DATA_DIR / "presentations"
        n_pres = 0
        if p_root.exists():
            for sub in sorted(p_root.iterdir()):
                if not sub.is_dir() or (sub.name.startswith('_') and sub.name!='_uploads'):
                    continue
                for f in sub.rglob("*"):
                    if f.is_file():
                        entries.append((f"presentations/{sub.name}/{f.relative_to(sub).as_posix()}", f))
                n_pres += sub.name!='_uploads'
        manifest["counts"]["presentations"] = {"items": n_pres}

    if 'agents' in cats:
        from ..agent_store import TaskStore
        store = TaskStore()
        rows = store.all() if store.path.exists() else []
        include_career = _career_enabled()
        rows = [r for r in rows if not r.get('input', {}).get('team_space')
                and (include_career or r.get('kind') == 'conversation')]
        # Logical snapshot avoids copying an SQLite file during a write transaction.
        entries.append(('agents/tasks.json', json.dumps(rows, ensure_ascii=False).encode('utf-8')))
        manifest['counts']['agents'] = {'items': len(rows)}

    for p in atts:
        if progress:
            progress(phase="scanning", stage="正在整理附件清单", current_file=p.name)
        rel = p.relative_to(DATA_DIR / "attachments")
        entries.append((f"memory/attachments/{rel.as_posix()}", p))

    if "llm_key" in cats:
        entries.append(("settings/llm.json",
                        json.dumps(config.get_llm_cfg(), ensure_ascii=False, indent=2).encode("utf-8")))
        for key in ('vision','image_gen'):
            entries.append((f'settings/{key}.json',json.dumps(config.settings.get(key,{}),ensure_ascii=False,indent=2).encode('utf-8')))
        manifest["counts"]["llm_key"] = {"has_key": bool(config.get_llm_cfg().get("api_key"))}

    if "embedding" in cats:
        entries.append(("settings/embedding.json",
                        json.dumps(config.get_embed_cfg(), ensure_ascii=False, indent=2).encode("utf-8")))
        manifest["counts"]["embedding"] = {"has_key": bool(config.get_embed_cfg().get("api_key"))}

    if archive_format == "compatible":
        secret_entries = [(name, data) for name, data in entries if name.startswith("settings/")]
        if secret_entries:
            secret_buf = io.BytesIO()
            with _open_for_write(secret_buf, password) as secret_zip:
                for name, data in secret_entries:
                    secret_zip.writestr(name, data)
            entries = [(name, data) for name, data in entries if not name.startswith("settings/")]
            entries.append(("settings/protected-settings.zip", secret_buf.getvalue()))
            manifest["protected_settings"] = True
        entries.append(("README.txt", (
            "个人记忆助手备份\n\n"
            "memory/：记忆 JSONL、向量与附件原件。\n"
            "todos/：待办 JSON 数据。\n"
            "resumes/：AI 简历数据。\n"
            "settings/protected-settings.zip：模型配置和密钥，单独使用备份密码保护。\n"
            "本通用 ZIP 的记忆和待办未加密，可以直接解压查看。\n"
            "恢复时选择原始 ZIP，填写备份密码，再点击应用内的“开始导入”。\n"
        ).encode("utf-8")))
    manifest["counts"]["attachments"] = len(atts)
    entries.append(("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")))
    return entries


def _write_export(req: ExportRequest, output, progress=None) -> None:
    cats = _validate_export(req)
    if account_id.get() and req.account_ids and req.account_ids != [account_id.get()]:
        records = accounts.authorize_accounts(req.account_ids, req.account_passwords)
        entries = []
        for record in records:
            with account_scope(record['id']):
                nested = io.BytesIO()
                single = ExportRequest(categories=cats, password=req.password, archive_format='encrypted')
                _write_export(single, nested, progress)
                entries.append((f"accounts/{record['id']}.zip", nested.getvalue()))
        entries.append(('manifest.json', json.dumps({'app':'personal-memory', 'version':3,
            'categories':cats, 'encrypted':req.archive_format == 'encrypted',
            'accounts':[{'id':r['id'], 'username':r['username']} for r in records]}).encode()))
    else:
        entries = _export_entries(cats, req.password, req.archive_format, progress)
        if account_id.get():
            identity = accounts.get_account(account_id.get())
            protected = io.BytesIO()
            with _open_for_write(protected, req.password) as z:
                z.writestr('identity.json', json.dumps({k:identity[k] for k in ('username','backup_verifier')}).encode())
            entries.append(('protected-account.zip', protected.getvalue()))
    sizes = []
    for name, item in entries:
        if progress:
            progress(phase="scanning", stage="正在统计备份大小", current_file=name)
        sizes.append(item.stat().st_size if isinstance(item, Path) else len(item))
    total = sum(sizes)
    done = 0
    if progress:
        progress(done=done, total=total, phase="packing", stage="正在打包备份",
                 total_files=len(entries), scanned_files=len(entries), current_file="")

    from .. import server_mode
    hide_names = server_mode.enabled() and os.getenv('PM_CLOUD_SCHEDULER') == '1'
    private_index = {}
    with _open_for_write(output, req.password if req.archive_format == "encrypted" else "") as zf:
        for index, ((name, item), size) in enumerate(zip(entries, sizes), 1):
            stored = Path(name).suffix.lower() in STORED_SUFFIXES
            stage = "正在加密写入文件" if stored and req.password and req.archive_format == "encrypted" else "正在写入文件" if stored else "正在快速压缩文件"
            def report():
                if progress:
                    progress(done=done, total=total, phase="packing", stage=stage,
                             file_index=index, current_file=name, packed_bytes=output.tell())
            report()
            public = str(index) if hide_names else name
            digest = hashlib.sha256() if hide_names else None
            info = getattr(zf, "zipinfo_cls", zipfile.ZipInfo)(public, date_time=time.localtime()[:6])
            info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            info._compresslevel = 1
            info.file_size = size
            source = item.open("rb") if isinstance(item, Path) else io.BytesIO(item)
            with source, zf.open(info, "w", force_zip64=size >= 2 * 1024**3) as target:
                while chunk := source.read(1024 * 1024):
                    report()  # 写入前也检查取消，避免继续处理下一块。
                    target.write(chunk)
                    if digest is not None:
                        digest.update(chunk)
                    done += len(chunk)
                    report()
            if digest is not None:
                private_index[public] = [name, digest.hexdigest()]
            if progress:
                progress(done=done, files_done=index, packed_bytes=output.tell())
        if hide_names:
            zf.writestr('private-index-v1', json.dumps(private_index).encode())
        if progress:
            progress(phase="finalizing", stage="正在完成 ZIP 文件目录", current_file="")


def _export_filename() -> str:
    return f"personal-memory-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"


@router.post("/export")
async def backup_export(req: ExportRequest):
    _validate_export(req)
    buf = io.BytesIO()
    await asyncio.to_thread(_write_export, req, buf)
    archive_size = buf.tell()
    buf.seek(0)

    def chunks():
        try:
            while chunk := buf.read(1024 * 1024):
                yield chunk
        finally:
            buf.close()

    return StreamingResponse(
        chunks(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{_export_filename()}"',
                 "Content-Length": str(archive_size)},
    )


@dataclass
class ExportJob:
    path: Path
    filename: str
    owner: str = field(default_factory=account_id.get)
    state: str = "queued"
    stage: str = "正在扫描数据"
    done: int = 0
    total: int = 0
    phase: str = "scanning"
    scanned_files: int = 0
    file_index: int = 0
    files_done: int = 0
    total_files: int = 0
    current_file: str = ""
    packed_bytes: int = 0
    updated_at: float = field(default_factory=time.monotonic)
    samples: deque = field(default_factory=deque)
    cancel_requested: threading.Event = field(default_factory=threading.Event)
    started_at: float = field(default_factory=time.monotonic)
    packing_at: float = 0
    finished_at: float = 0
    error: str = ""


_export_jobs: dict[str, ExportJob] = {}
_jobs_lock = threading.Lock()


def _cleanup_job(job_id: str) -> None:
    with _jobs_lock:
        job = _export_jobs.pop(job_id, None)
    if job:
        job.path.unlink(missing_ok=True)


def _prune_jobs() -> None:
    now = time.monotonic()
    with _jobs_lock:
        expired = [job_id for job_id, job in _export_jobs.items()
                   if job.finished_at and now - job.finished_at > 3600]
    for job_id in expired:
        _cleanup_job(job_id)


def _run_export_job(job: ExportJob, req: ExportRequest) -> None:
    def progress(**updates) -> None:
        if job.cancel_requested.is_set():
            raise ExportCancelled()
        now = time.monotonic()
        with _jobs_lock:
            if updates.get("phase") == "packing" and not job.packing_at:
                job.packing_at = now
                job.samples.append((now, 0))
            job.state = "running"
            for key, value in updates.items():
                setattr(job, key, value)
            job.updated_at = now
            if job.packing_at and (not job.samples or now - job.samples[-1][0] >= 0.2):
                job.samples.append((now, job.done))
                while len(job.samples) > 2 and now - job.samples[1][0] > 5:
                    job.samples.popleft()

    try:
        with job.path.open("wb") as output:
            _write_export(req, output, progress)
        with _jobs_lock:
            if job.cancel_requested.is_set():
                raise ExportCancelled()
            job.state = "ready"
            job.stage = "打包完成，准备下载"
            job.done = job.total
            job.finished_at = time.monotonic()
            job.packed_bytes = job.path.stat().st_size
    except ExportCancelled:
        job.path.unlink(missing_ok=True)
        with _jobs_lock:
            job.state = "cancelled"
            job.stage = "打包已取消"
            job.finished_at = time.monotonic()
    except Exception as exc:
        log.exception("备份导出失败")
        job.path.unlink(missing_ok=True)
        with _jobs_lock:
            job.state = "failed"
            job.error = str(exc) or "备份导出失败"
            job.finished_at = time.monotonic()


@router.post("/export/jobs")
async def backup_export_start(req: ExportRequest):
    _validate_export(req)
    _prune_jobs()
    with tempfile.NamedTemporaryFile(prefix="personal-memory-export-", suffix=".zip", delete=False) as temp:
        path = Path(temp.name)
    job_id = uuid4().hex
    job = ExportJob(path=path, filename=_export_filename())
    with _jobs_lock:
        _export_jobs[job_id] = job
    accounts.track_task(asyncio.create_task(asyncio.to_thread(_run_export_job, job, req)), '备份打包')
    return {"job_id": job_id}


@router.get("/export/jobs/{job_id}")
async def backup_export_status(job_id: str):
    with _jobs_lock:
        job = _export_jobs.get(job_id)
        if job is None or job.owner != account_id.get():
            raise HTTPException(404, "备份任务不存在或已过期")
        state, stage, done, total = job.state, job.stage, job.done, job.total
        now = time.monotonic()
        elapsed = (job.finished_at or now) - job.started_at
        last_update = now - job.updated_at
        sample_at, sample_bytes = job.samples[0] if job.samples else (now, done)
        speed = (done - sample_bytes) / max(0.001, now - sample_at) if state == "running" else 0
        eta = round((total - done) / speed) if job.phase == "packing" and speed > 0 and last_update < 10 else None
        extra = {"phase": job.phase, "current_file": job.current_file,
                 "scanned_files": job.scanned_files, "file_index": job.file_index,
                 "files_done": job.files_done, "total_files": job.total_files,
                 "packed_bytes": job.packed_bytes, "speed_bytes_per_second": round(speed),
                 "elapsed_seconds": round(elapsed), "last_update_seconds": round(last_update),
                 "cancel_requested": job.cancel_requested.is_set()}
        error, filename = job.error, job.filename
    percent = 100 if state == "ready" else min(99, round(100 * done / total, 1)) if total else 0
    return {"state": state, "stage": stage, "percent": percent,
            "processed_bytes": done, "total_bytes": total, "eta_seconds": eta,
            "filename": filename if state == "ready" else None, "error": error, **extra}


@router.post("/export/jobs/{job_id}/cancel")
async def backup_export_cancel(job_id: str):
    with _jobs_lock:
        job = _export_jobs.get(job_id)
        if job is None or job.owner != account_id.get():
            raise HTTPException(404, "备份任务不存在或已过期")
        if job.state not in {"queued", "running"}:
            raise HTTPException(409, "任务已经结束")
        job.cancel_requested.set()
    return {"cancel_requested": True}


@router.get("/export/jobs/{job_id}/download")
async def backup_export_download(job_id: str):
    with _jobs_lock:
        job = _export_jobs.get(job_id)
        if job is None or job.owner != account_id.get():
            raise HTTPException(404, "备份任务不存在或已过期")
        if job.state != "ready" or not job.path.is_file():
            raise HTTPException(409, "备份尚未完成")
    response = FileResponse(job.path, filename=job.filename, media_type="application/zip",
                            background=BackgroundTask(_cleanup_job, job_id))
    response.chunk_size = 1024 * 1024
    return response


# ---------------------------------------------------------------------------
# 预览 / 导入
# ---------------------------------------------------------------------------
def _restore_names(entries):
    if 'private-index-v1' not in entries:
        return entries
    try:
        index = json.loads(entries.pop('private-index-v1'))
        if not isinstance(index, dict) or set(index) != set(entries):
            raise ValueError()
        restored = {}
        for key, (name, digest) in index.items():
            if not isinstance(name, str) or name in restored or hashlib.sha256(entries[key]).hexdigest() != digest:
                raise ValueError()
            restored[name] = entries[key]
        return restored
    except (ValueError, TypeError, KeyError):
        raise HTTPException(400, '备份文件清单不完整或内容不匹配') from None


def _read_archive(data: bytes, password: str) -> dict[str, bytes]:
    if not data:
        raise HTTPException(400, "备份文件为空（0 字节），请等待导出完成后重新选择有效的 ZIP 文件")
    bad_zip_errors = (zipfile.BadZipFile,) + ((pyzipper.BadZipFile,) if pyzipper else ())
    try:
        entries: dict[str, bytes] = {}
        with _open_for_read(data, password) as z:
            infos = z.infolist()
            if len({i.filename for i in infos}) != len(infos):
                raise HTTPException(400, '备份包含重复条目')
            if 'private-index-v1' in z.namelist() and any(
                    not i.flag_bits & 1 or getattr(i,'wz_aes_strength',None) != 3 for i in infos):
                raise HTTPException(400, '私有备份的加密信息不完整')
            from .. import server_mode
            if server_mode.enabled() and (len(infos) > 50000 or sum(i.file_size for i in infos) > 256*1024**2):
                raise HTTPException(413, '备份超出在线恢复容量，请分批导入或使用管理员离线恢复')
            if any(info.flag_bits & 1 for info in infos) and not password:
                raise HTTPException(400, "该备份已加密，请填写导出时设置的备份密码")
            if pyzipper is None and any(info.compress_type == 99 for info in infos):
                raise HTTPException(500, "当前应用缺少 AES 解密组件，请更新安装包后恢复备份")
            for info in infos:
                if info.is_dir():
                    continue
                entries[info.filename] = z.read(info)
    except HTTPException:
        raise
    except bad_zip_errors as exc:
        log.warning("备份 ZIP 结构或完整性检查失败")
        raise HTTPException(400, "备份 ZIP 不完整或校验失败，请使用导出完成的原文件") from exc
    except NotImplementedError as exc:
        raise HTTPException(400, "该 ZIP 使用了当前应用不支持的压缩或加密格式") from exc
    except RuntimeError as exc:
        if "Bad password" in str(exc):
            raise HTTPException(400, "备份密码不匹配，请检查导出时的密码（包括空格和大小写）") from exc
        log.exception("备份解密组件运行失败")
        raise HTTPException(500, "备份读取组件出现错误，请查看应用日志") from exc
    except Exception as exc:
        log.exception("备份读取失败")
        raise HTTPException(500, "备份读取失败，请查看应用日志中的具体原因") from exc
    return _restore_names(entries)


def _read_zip(file: UploadFile, password: str) -> dict[str, bytes]:
    file.file.seek(0)
    entries = _read_archive(file.file.read(), password)
    if "manifest.json" not in entries:
        raise HTTPException(400, "不是有效的备份包（缺少 manifest.json）")
    try:
        manifest = json.loads(entries["manifest.json"])
        if not isinstance(manifest, dict) or not isinstance(manifest.get("categories"), list):
            raise ValueError("invalid manifest")
    except (ValueError, TypeError):
        raise HTTPException(400, "备份清单格式无效")
    if manifest.get('accounts'):
        current = accounts.get_account(account_id.get())
        candidate = next((a for a in manifest['accounts'] if current and a.get('username') == current['username']), None)
        if not candidate or not re.fullmatch(r'[a-f0-9]{32}', candidate.get('id', '')):
            raise HTTPException(403, '备份中没有当前账号，请先注册并登录对应账号')
        data = entries.get(f"accounts/{candidate['id']}.zip")
        if not data:
            raise HTTPException(400, '账号备份数据缺失')
        return _read_zip(UploadFile(file=io.BytesIO(data), filename='account.zip'), password)
    if account_id.get():
        if 'protected-account.zip' not in entries and 'identity.json' not in entries:
            raise HTTPException(403, '该旧备份没有账号凭据，不能自动导入新账号；旧数据仍保留在本地')
        try:
            identity = json.loads(_read_archive(entries.pop('protected-account.zip'), password)['identity.json']) if 'protected-account.zip' in entries else json.loads(entries.pop('identity.json'))
        except (KeyError, ValueError, TypeError):
            raise HTTPException(400, '账号备份信息不完整')
        matched = accounts.matching_account(identity)
        if matched['id'] != account_id.get():
            raise HTTPException(403, '只能向相同用户名和密码的已注册账号恢复数据')
    if "settings/protected-settings.zip" in entries:
        protected = _read_archive(entries.pop("settings/protected-settings.zip"), password)
        for name, data in protected.items():
            if name not in {"settings/llm.json", "settings/embedding.json", "settings/vision.json", "settings/image_gen.json"}:
                raise HTTPException(400, "备份中的模型配置文件结构无效")
            entries[name] = data
    return entries


def _parse_jsonl(data: bytes) -> list[dict]:
    out = []
    for line in data.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if line:
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    out.append(item)
            except Exception:
                continue
    return out


@router.post("/preview")
async def backup_preview(file: UploadFile = File(...), password: str = Form(""),
                         account_ids: str = Form('[]'), account_passwords: str = Form('{}')):
    if isinstance(account_ids, str) and account_ids != '[]':
        try:
            selected, passwords = json.loads(account_ids), json.loads(account_passwords)
        except (ValueError, TypeError):
            raise HTTPException(400, '账号选择格式错误')
        records = accounts.authorize_accounts(selected, passwords)
        if records and records[0]['id'] != account_id.get():
            with account_scope(records[0]['id']):
                return await backup_preview(file, password)
    entries = _read_zip(file, password)
    try:
        manifest = json.loads(entries["manifest.json"])
    except (ValueError, TypeError):
        raise HTTPException(400, "备份清单格式无效")
    declared = manifest.get("categories", [])
    preview = {"categories": [], "encrypted": bool(manifest.get("encrypted") or manifest.get("protected_settings"))}

    if "memory" in declared or any(f"memory/{name}" in entries for name in MEMORY_FILES[:3]):
        sem = _parse_jsonl(entries.get("memory/memories.semantic.long.jsonl", b""))
        epi = _parse_jsonl(entries.get("memory/memories.episodic.mid.jsonl", b""))
        work = _parse_jsonl(entries.get("memory/memories.working.short.jsonl", b""))
        atts = [k for k in entries if k.startswith("memory/attachments/")]
        preview["categories"].append({"key": "memory", "label": "记忆库（含附件）",
                                      "semantic": len(sem), "episodic": len(epi),
                                      "working": len(work),
                                      "attachments": len(atts)})
    if "todos" in declared or "todos/todos.json" in entries:
        try:
            n = len(json.loads(entries.get("todos/todos.json", b"[]")))
        except Exception:
            n = 0
        preview["categories"].append({"key": "todos", "label": "待办事项", "items": n})
    from ..plugins import available
    if ('diet' in declared or 'diet/journal.json' in entries) and not available('diet'):
        preview['categories'].append({'key':'diet','label':'饮食与体重记录'})
    elif 'diet' in declared or 'diet/journal.json' in entries:
        from ..diet_backup import validate
        try: data = validate(entries.get('diet/journal.json', b''))
        except (ValueError, TypeError, KeyError, AttributeError): raise HTTPException(400, '饮食备份格式无效') from None
        preview['categories'].append({'key':'diet','label':'饮食与体重记录','items':sum(map(len,data.values()))})
    if "resumes" in declared or "resumes/resume_data.json" in entries \
            or any(k.startswith("resumes/resumes/") for k in entries):
        n = len([k for k in entries if k.startswith("resumes/resumes/")])
        if entries.get("resumes/resume_data.json", b"").strip():
            n += 1  # 旧版单文件备份
        preview["categories"].append({"key": "resumes", "label": "AI 简历数据",
                                      "items": n})
    if "settings/llm.json" in entries:
        preview["categories"].append({"key": "llm_key", "label": "模型 API Key"})
    if "settings/embedding.json" in entries:
        preview["categories"].append({"key": "embedding", "label": "嵌入模型"})
    pres_ids = {k.split("/")[1] for k in entries if k.startswith("presentations/")
                and "/" in k[len("presentations/"):] and not k.split('/')[1].startswith('_')} if any(k.startswith("presentations/") for k in entries) else set()
    material_ids={k.split('/')[2] for k in entries if k.startswith('presentations/_uploads/') and len(k.split('/'))>3}
    if "presentations" in declared or pres_ids:
        preview["categories"].append({"key": "presentations", "label": "学术PPT数据",
                                      "items": len(pres_ids), 'material_groups':len(material_ids)})
    if 'agents' in declared or 'agents/tasks.json' in entries:
        try:
            rows = json.loads(entries.get('agents/tasks.json', b'[]'))
            if not isinstance(rows, list):
                raise ValueError()
        except (ValueError, TypeError):
            raise HTTPException(400, 'Agent 任务备份格式无效') from None
        preview['categories'].append({'key': 'agents', 'label': '对话、求职与面试 Agent 任务', 'items': len(rows)})
    for pid,label in RECORD_BACKUPS.items():
        name=pid+'/records.json'
        if name in entries:
            groups=_extension_rows(pid,entries[name]) if available(pid) else {}
            report={}
            if groups:
                store=CoreStore(DATA_DIR)
                with store.transaction():
                    for key,items in groups.items():
                        new_rows(store.read(key),items,pid,report)
            preview['categories'].append({'key':pid,'label':label,'items':sum(map(len,groups.values())),
                                          'record_plugin':True,'conflicts':report.get('conflicts',{}).get(pid,0)})
    required = dict(BACKUP_OWNERS)
    if any(c['key']=='agents' for c in preview['categories']) and any(
            isinstance(row,dict) and row.get('kind')!='conversation' for row in rows):
        required['agents']='career'
    for category in preview['categories']:
        pid = required.get(category['key'])
        if pid and not available(pid):
            from ..plugins import OFFICIAL
            category['requires_plugin'] = OFFICIAL[pid][0]
    return preview


@router.post("/import")
async def backup_import(file: UploadFile = File(...), password: str = Form(""),
                        mode: str = Form("merge"), categories: str = Form('["memory","todos","llm_key","embedding"]'),
                        account_ids: str = Form('[]'), account_passwords: str = Form('{}')):
    if mode not in ("merge", "replace"):
        raise HTTPException(400, "mode 必须是 merge 或 replace")
    try:
        wanted = set(json.loads(categories))
    except Exception:
        raise HTTPException(400, "categories 格式错误")
    try:
        selected, passwords = json.loads(account_ids if isinstance(account_ids, str) else '[]'), json.loads(account_passwords if isinstance(account_passwords, str) else '{}')
        if not isinstance(selected, list) or not isinstance(passwords, dict):
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(400, '账号选择格式错误')
    if selected and selected != [account_id.get()]:
        records = accounts.authorize_accounts(selected, passwords)
        file.file.seek(0)
        outer = _read_archive(file.file.read(), password)
        try:
            manifest = json.loads(outer['manifest.json'])
            archived = manifest['accounts']
        except (ValueError, KeyError, TypeError):
            raise HTTPException(400, '请选择多账号备份包')
        validated = []
        # Validate every selected identity before restoring any account.
        for record in records:
            candidate = next((a for a in archived if a.get('username') == record['username']), None)
            if not candidate or not re.fullmatch(r'[a-f0-9]{32}', candidate.get('id', '')):
                raise HTTPException(403, '备份中缺少所选账号：' + record['username'])
            data = outer.get(f"accounts/{candidate['id']}.zip")
            if not data:
                raise HTTPException(400, '账号备份数据缺失')
            with account_scope(record['id']):
                validated.append((record, _read_zip(UploadFile(file=io.BytesIO(data)), password)))
        results = {}
        for record, entries in validated:
            with account_scope(record['id']):
                results[record['username']] = await _import_entries(entries, wanted, mode)
        return {'mode':mode, 'imported':{'accounts':len(results)}, 'accounts':results}
    entries = _read_zip(file, password)
    return await _import_entries(entries, wanted, mode)


def _write_import_file(entries, key, target):
    # Final path appears only once the complete file is flushed. A retry never accepts a half-copy.
    import os
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name('.pm-import-' + uuid4().hex + '.part')
    try:
        if hasattr(entries, 'copy_to'): entries.copy_to(key, temporary)
        else: temporary.write_bytes(entries[key])
        with temporary.open('r+b') as handle: handle.flush(); os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


async def _import_entries(entries, wanted, mode, *, rebuild_vectors=True, preserve_empty_vectors=False):
    _require_plugins(wanted)
    extensions={pid:_extension_rows(pid,entries[pid+'/records.json']) for pid in RECORD_BACKUPS
                if pid in wanted and pid+'/records.json' in entries}
    mobile_rows=None
    if 'memory' in wanted and 'memory/mobile-workspace.json' in entries:
        from ..mobile_backup import validate as validate_mobile
        try:mobile_rows=validate_mobile(entries['memory/mobile-workspace.json'])
        except (ValueError,TypeError,KeyError):raise HTTPException(400,'移动资料备份校验失败，尚未恢复数据') from None
    routine_rows={}
    from ..routines import validate_backup as validate_routines,TEMPLATES,RUNS
    for category,path,kind,key in [('memory','memory/routines.json','templates',TEMPLATES),('agents','agents/routine-runs.json','runs',RUNS)]:
        if category in wanted and path in entries:
            try:routine_rows[key]=validate_routines(entries[path],kind)
            except (ValueError,TypeError,KeyError):raise HTTPException(400,'流程备份格式无效，尚未恢复数据') from None
    goal_rows=None
    if 'memory' in wanted and 'memory/goals.json' in entries:
        from ..goals import validate_backup
        try:goal_rows=validate_backup(entries['memory/goals.json'])
        except (ValueError,TypeError,KeyError):raise HTTPException(400,'目标备份格式无效，尚未恢复数据') from None
    diet_rows = None
    if 'diet' in wanted and 'diet/journal.json' in entries:
        from ..diet_backup import validate
        try: diet_rows = validate(entries['diet/journal.json'])
        except (ValueError, TypeError, KeyError, AttributeError): raise HTTPException(400, '饮食备份校验失败，尚未恢复数据') from None
    category_rows, category_remap = None, {}
    if 'memory' in wanted:
        from ..memory import categories as memory_categories
        try:
            category_rows, category_remap = memory_categories.restore_plan(
                entries.get('memory/memory-categories.json'), mode,
                _parse_jsonl(entries.get('memory/memories.semantic.long.jsonl', b'')))
        except (ValueError, TypeError, KeyError, AttributeError):
            raise HTTPException(400, '记忆分类备份格式无效，尚未恢复数据') from None
    agent_rows = None
    if 'agents' in wanted and 'agents/tasks.json' in entries:
        from ..agent_store import ACTIVE, TaskStore, prepare_restore
        store = TaskStore()
        if any(key[0] == str(store.path.resolve()) for key in ACTIVE):
            raise HTTPException(409, '请先完成或取消 Agent 任务，再恢复备份')
        try:
            agent_rows = json.loads(entries['agents/tasks.json'])
            if not isinstance(agent_rows, list):
                raise ValueError()
            if any(isinstance(r, dict) and r.get('kind') != 'conversation' for r in agent_rows):
                from ..plugins import require
                require('career')
            prepare_restore(agent_rows)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise HTTPException(400, 'Agent 任务备份格式无效') from None
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    result = {"mode": mode, "imported": {}, "skipped": {}}

    # 附件由记忆与待办共用；仅选择待办时也要恢复原件。
    if "memory" in wanted or "todos" in wanted:
        att_dir = (DATA_DIR / "attachments").resolve()
        att_files = [k for k in entries if k.startswith("memory/attachments/")]
        new_att = 0
        for key in att_files:
            rel = key[len("memory/attachments/"):]
            target = (att_dir / rel).resolve()
            if not target.is_relative_to(att_dir):
                raise HTTPException(400, "备份包包含无效附件路径")
            if target.exists():
                result["skipped"].setdefault("attachments", 0)
                result["skipped"]["attachments"] += 1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            _write_import_file(entries,key,target)
            new_att += 1
        result["imported"]["attachments"] = new_att

    # One transaction for all selected core data, including categories and undo/history metadata.
    database = CoreStore(DATA_DIR)
    try:
        with database.transaction() as db:
            if mode=='replace' and account_id.get() and {'memory','todos'}.intersection(wanted):
                from ..data_center import checkpoint
                if (DATA_DIR/'record-recovery'/'daily.enabled').is_file():
                    result['recovery_point']=checkpoint('guard')
            for pid,groups in extensions.items():
                added=0
                for key,rows in groups.items():
                    previous={r['id']:r for r in database.read(key)}
                    current=list(previous.values()) if mode!='replace' else []
                    fresh=new_rows(current,rows,pid,result)
                    if len(current)+len(fresh)>20000:
                        raise ValueError('合并后插件数据超过上限')
                    if pid == 'readinglist':
                        # Merge preserves annotations even for a URL saved on both devices.
                        urls = {r['url'] for r in current if not r['archived']}
                        for link in fresh:
                            if not link['archived']:
                                link['archived'] = link['url'] in urls
                                urls.add(link['url'])
                    for row in fresh:
                        if 'revision' in row:
                            row['revision']=max(row['revision'],previous.get(row['id'],{}).get('revision',0))+1
                    if fresh or mode=='replace':
                        database.replace(key,current+fresh)
                    added+=len(fresh)
                result['imported'][pid]=added
            if mobile_rows is not None:
                from ..mobile_backup import restore as restore_mobile
                result['imported']['mobile_workspace']=restore_mobile(database,mobile_rows,mode,result)
            for key,incoming in routine_rows.items():
                before={r['id']:r for r in database.read(key)}
                existing=list(before.values()) if mode!='replace' else []
                fresh=new_rows(existing,incoming,'routines',result)
                if key==TEMPLATES:
                    for r in fresh:r['revision']=max(r['revision'],before.get(r['id'],{}).get('revision',0))+1
                combined=[*existing,*fresh]
                if len(combined)>(100 if key==TEMPLATES else 200):raise ValueError('合并后流程记录超过当前上限')
                database.replace(key,combined)
                result['imported']['routine_templates' if key==TEMPLATES else 'routine_runs']=len(combined)
            if goal_rows is not None:
                from ..goals import COLLECTION as GOALS
                previous={r['id']:r for r in database.read(GOALS)}
                existing=list(previous.values()) if mode!='replace' else []
                fresh=new_rows(existing,goal_rows,'goals',result)
                for r in fresh:
                    r['revision']=max(r['revision'],previous.get(r['id'],{}).get('revision',0))+1
                combined=[*existing,*fresh]
                if len(combined)>100:raise ValueError('合并后目标数量超过100')
                database.replace(GOALS,combined)
                result['imported']['goals']=len(combined)
            if 'recycle-bin/records.json' in entries and ('todos' in wanted or 'memory' in wanted):
                from ..recycle_bin import restore_backup
                restore_backup(database,json.loads(entries['recycle-bin/records.json']),wanted,mode)
            if diet_rows is not None:
                from ..diet_backup import restore
                if mode == 'merge':
                    for key,rows in diet_rows.items():
                        new_rows(database.read(key),rows,'diet',result)
                result['imported']['diet'] = restore(db, diet_rows, mode)
            restore_vectors = False
            vector_meta = None
            if 'memory' in wanted:
                empty = not any(database.read(key) for key in ('semantic.long', 'episodic.mid', 'working.short'))
                restore_vectors = mode == 'replace' or preserve_empty_vectors and empty
                if restore_vectors and 'memory/vectors.npy' in entries and 'memory/index.json' in entries:
                    import numpy as np
                    matrix = np.load(io.BytesIO(entries['memory/vectors.npy']), allow_pickle=False)
                    vector_meta = json.loads(entries['memory/index.json'])
                    if (matrix.ndim != 2 or not np.isfinite(matrix).all() or matrix.shape[0] != len(vector_meta.get('ids', []))
                            or matrix.shape[1] != vector_meta.get('dimension')):
                        raise ValueError('向量缓存与索引不一致')
                    db.execute("INSERT INTO artifacts VALUES ('vectors',?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,metadata=excluded.metadata",
                               (entries['memory/vectors.npy'], json.dumps(vector_meta)))
                elif mode == 'replace':
                    db.execute("INSERT INTO artifacts VALUES ('vectors',?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,metadata=excluded.metadata",
                               (b'', json.dumps({'count':0,'dimension':0,'model':'','ids':[]})))
            if 'memory' in wanted:
                from ..memory.schema import MemoryItem
                counts = {}
                for collection in ('semantic.long', 'episodic.mid', 'working.short'):
                    key = 'memory/memories.' + collection + '.jsonl'
                    incoming = [MemoryItem.model_validate(row).model_dump(mode='json')
                                for row in (json.loads(line) for line in entries.get(key, b'').decode('utf-8-sig').splitlines() if line.strip())]
                    for row in incoming:
                        vid = row.get('vector_id')
                        if not (vector_meta and isinstance(vid, int) and 0 <= vid < len(vector_meta['ids']) and vector_meta['ids'][vid] == row['id']):
                            row['vector_id'] = None  # Only a complete validated cache keeps exported row numbers.
                        row['category'] = category_remap.get(row.get('category'), row.get('category'))
                    current = database.read(collection) if mode != 'replace' else []
                    fresh = new_rows(current, incoming, 'memory', result)
                    database.replace(collection, current + fresh)
                    counts[collection.split('.')[0]] = len(fresh)
                if category_rows is not None: database.replace('categories', category_rows)
                result['imported']['memory'] = 'replace' if mode == 'replace' else counts
                result['skipped']['memory_duplicates'] = result.get('duplicates',{}).get('memory',0)
            if 'todos' in wanted:
                imported = json.loads(entries.get('todos/todos.json', b'[]'))
                # Reject the complete transaction instead of silently dropping malformed items.
                imported = database._validate('todos', imported)
                current = database.read('todos') if mode != 'replace' else []
                fresh = new_rows(current, imported, 'todos', result) if mode == 'merge' else imported
                database.replace('todos', current + fresh)
                result['imported']['todos'] = len(current) + len(fresh)
                result['skipped']['todos_duplicates'] = result.get('duplicates',{}).get('todos',0)
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(400, '核心数据校验失败，记忆、分类、待办及饮食均未恢复') from exc
    if 'memory' in wanted:
        from ..memory import semantic_memory, episodic_memory, working_memory, summarizer
        from ..persistence.vector_store import vector_store
        vector_store._load()
        semantic_memory._load(); episodic_memory._load()
        working_memory._items = JsonlStore.read('working', 'short')
        # Existing vector files are derived data; imported row numbers must never reference them.
        cursor_path = DATA_DIR / 'working-cursors.json'
        if 'memory/working-cursors.json' in entries and (mode == 'replace' or not cursor_path.exists()):
            cursor_path.write_bytes(entries['memory/working-cursors.json'])
        summarizer._load_cursors()

    # ---- AI 简历（多简历 + 旧版单文件兼容 + 模板） ----
    if "resumes" in wanted and ("resumes/resume_data.json" in entries
                               or any(k.startswith("resumes/resumes/") for k in entries)
                               or any(k.startswith("resumes/templates/") for k in entries)
                               or "resumes" in json.loads(entries["manifest.json"]).get("categories", [])):
        # 新格式：resumes/resumes/<id>.json，合并模式跳过已存在的 id
        rdir = (DATA_DIR / "resumes").resolve()
        new_files = [k for k in entries if k.startswith("resumes/resumes/")]
        added = replaced = skipped_r = 0
        for key in new_files:
            name = key[len("resumes/resumes/"):]
            data = entries[key]
            if "/" in name or "\\" in name or not name.endswith(".json"):
                raise HTTPException(400, "备份包含无效简历路径")
            t = rdir / name
            if mode != "replace" and t.exists():
                skipped_r += 1
                continue
            try:
                json.loads(data)
            except Exception:
                raise HTTPException(400, f"备份中的简历文件格式错误（{name}）")
            rdir.mkdir(parents=True, exist_ok=True)
            existed = t.exists()
            t.write_bytes(data)
            replaced += existed
            added += not existed
        result["imported"]["resumes"] = {"added": added, "replaced": replaced}
        if skipped_r:
            result["skipped"]["resumes_existing"] = skipped_r
        # 旧版单文件备份 → 恢复为一份新简历
        legacy = entries.get("resumes/resume_data.json", b"")
        if legacy.strip():
            try:
                parsed = json.loads(legacy)
                if not isinstance(parsed, dict):
                    raise ValueError
            except Exception:
                raise HTTPException(400, "备份中的旧版简历数据格式错误")
            from .resume import _atomic_write_json, _new_rid
            rdir.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(rdir / f"{_new_rid()}.json",
                               {"name": "恢复的简历", "state": parsed})
            result["imported"]["resumes_legacy"] = 1
        # 导入的自定义模板（通用渲染器配置 + 预览图）
        tpl_root = (DATA_DIR / "resume_templates").resolve()
        tpl_files = [k for k in entries if k.startswith("resumes/templates/")]
        tpl_added = 0
        for key in tpl_files:
            rel = key[len("resumes/templates/"):]
            t = (tpl_root / rel).resolve()
            if not str(t).startswith(str(tpl_root) + "\\") and not str(t).startswith(str(tpl_root) + "/"):
                raise HTTPException(400, "备份包包含无效模板路径")
            if mode != "replace" and t.exists():
                continue
            t.parent.mkdir(parents=True, exist_ok=True)
            _write_import_file(entries,key,t)
            tpl_added += 1
        if tpl_files and (tpl_added or mode == "replace"):
            result["imported"]["resume_templates"] = tpl_added if mode != "replace" else len(tpl_files)

    # ---- 学术PPT（presentations/<id>/ 整目录，合并模式跳过已存在作品） ----
    pres_keys = [k for k in entries if k.startswith("presentations/")]
    if "presentations" in wanted and pres_keys:
        p_root = (DATA_DIR / "presentations").resolve()
        # 先按 pid 过滤（写第一个文件就会建目录，不能边写边判断）
        pid_files: dict[str, list[tuple[str, str]]] = {}
        for key in pres_keys:
            rel = key[len("presentations/"):]
            if not rel or (rel.startswith('_') and not re.fullmatch(r'_uploads/[0-9a-f]{12}/.+',rel)) or rel.endswith('/'):
                continue
            pid = '/'.join(rel.split('/')[:2]) if rel.startswith('_uploads/') else rel.split('/',1)[0]
            t = (p_root / rel).resolve()
            if not str(t).startswith(str(p_root) + "\\") and not str(t).startswith(str(p_root) + "/"):
                raise HTTPException(400, "备份包包含无效学术PPT路径")
            pid_files.setdefault(pid, []).append((key, rel))
        pres_added = pres_skipped = 0
        for pid, items in pid_files.items():
            if mode != "replace" and (p_root / pid).exists():
                pres_skipped += 1
                continue
            for key, rel in items:
                t = (p_root / rel).resolve()
                t.parent.mkdir(parents=True, exist_ok=True)
                _write_import_file(entries,key,t)
                pres_added += 1
        result["imported"]["presentations"] = pres_added
        if pres_skipped:
            result["skipped"]["presentations_existing"] = pres_skipped

    if agent_rows is not None:
        try:
            result['imported']['agents'] = store.restore(agent_rows, mode, preserve_career=not _career_enabled())
        except (ValueError, KeyError, TypeError):
            raise HTTPException(400, 'Agent 任务记录无效') from None

    # ---- 模型 API Key / 嵌入模型 ----
    for cat, key, name in [("llm_key", "llm", "settings/llm.json"),
                           ('llm_key','vision','settings/vision.json'),
                           ('llm_key','image_gen','settings/image_gen.json'),
                           ("embedding", "embedding", "settings/embedding.json")]:
        if cat in wanted and name in entries:
            try:
                cfg = json.loads(entries[name])
            except Exception:
                continue
            config.update({key: cfg})   # 深合并 + 热重载
            result["imported"][cat] = "updated"

    await __import_reload_notify(result)
    return result


async def __import_reload_notify(result):
    from ..events.bus import bus
    await bus.publish({
        "type": "system.info", "memory_type": None, "storage_tier": None,
        "summary": f"📦 备份导入完成（{result['mode']}）",
        "data": {"imported": result["imported"]},
    })


# ---------------------------------------------------------------------------
# 自动备份：每天首次打开应用时打包四类数据到 data/backups/，保留最近 10 份
# ---------------------------------------------------------------------------
def auto_backup() -> dict | None:
    """检查今天是否已备份，未备份则生成。返回结果 dict 或 None（今天已备份）。"""
    from .. import server_mode
    if server_mode.enabled():
        return None  # Cloud snapshots are made outside the web service.
    import io as _io
    from datetime import datetime as _dt
    backups_dir = DATA_DIR / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    today = _dt.now().strftime("%Y%m%d")
    for p in backups_dir.glob("auto-*.zip"):
        if today in p.name:
            return None
    # 打包六类全量（不含密码：本地文件由用户自行保管）
    req = ExportRequest(categories=["memory", "todos", "llm_key", "embedding", "resumes",
                                    "presentations", "agents", "diet"], password="")
    import asyncio
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = None
    # 在可能的异步环境中直接同步构建（复用导出逻辑的同步部分）
    from ..plugins import available
    cats = [c for c in req.categories if c not in ('diet','resumes','presentations') or
            available({'diet':'diet','resumes':'career','presentations':'ppt'}[c])]
    entries: list[tuple[str, bytes]] = []
    counts = {}
    if "memory" in cats:
        atts = _attachment_files()
        memory_entries,_ = _memory_backup_entries()
        for name,data in memory_entries:
            entries.append((name,data.read_bytes() if isinstance(data,Path) else data))
        for pp in atts:
            rel = pp.relative_to(DATA_DIR / "attachments")
            entries.append((f"memory/attachments/{rel.as_posix()}", pp.read_bytes()))
        counts["memory_attachments"] = len(atts)
    if "todos" in cats:
        entries.append(("todos/todos.json", CoreStore(DATA_DIR).export_bytes('todos')))
    if 'diet' in cats:
        from ..diet_backup import export_bytes
        data, count = export_bytes()
        entries.append(('diet/journal.json', data)); counts['diet'] = {'items': count}
    if "resumes" in cats:
        rdir = DATA_DIR / "resumes"
        if rdir.exists():
            for f in sorted(rdir.glob("*.json")):
                entries.append((f"resumes/resumes/{f.name}", f.read_bytes()))
        tpl_dir = DATA_DIR / "resume_templates"
        if tpl_dir.exists():
            for sub in tpl_dir.iterdir():
                if sub.is_dir():
                    for f in sub.iterdir():
                        if f.is_file():
                            entries.append((f"resumes/templates/{sub.name}/{f.name}", f.read_bytes()))
    if "presentations" in cats:
        p_root = DATA_DIR / "presentations"
        if p_root.exists():
            for sub in p_root.iterdir():
                if not sub.is_dir() or (sub.name.startswith('_') and sub.name!='_uploads'):
                    continue
                for f in sub.rglob("*"):
                    if f.is_file():
                        entries.append((f"presentations/{sub.name}/{f.relative_to(sub).as_posix()}",
                                        f.read_bytes()))
    if "llm_key" in cats:
        entries.append(("settings/llm.json", json.dumps(config.get_llm_cfg(), ensure_ascii=False, indent=2).encode("utf-8")))
        for key in ('vision','image_gen'):
            entries.append((f'settings/{key}.json',json.dumps(config.settings.get(key,{}),ensure_ascii=False,indent=2).encode('utf-8')))
    if "embedding" in cats:
        entries.append(("settings/embedding.json", json.dumps(config.get_embed_cfg(), ensure_ascii=False, indent=2).encode("utf-8")))
    if 'agents' in cats:
        from ..agent_store import TaskStore
        store = TaskStore()
        rows = store.all() if store.path.exists() else []
        include_career = _career_enabled()
        rows = [r for r in rows if not r.get('input', {}).get('team_space')
                and (include_career or r.get('kind') == 'conversation')]
        entries.append(('agents/tasks.json', json.dumps(rows, ensure_ascii=False).encode('utf-8')))
        counts['agents'] = {'items': len(rows)}
        from ..routines import RUNS
        entries.append(('agents/routine-runs.json',json.dumps(CoreStore(DATA_DIR).read(RUNS),ensure_ascii=False).encode()))
    stamp = _dt.now().strftime("%Y%m%d-%H%M")
    manifest = {"app": "personal-memory", "version": 1, "type": "auto",
                "created_at": _dt.now().isoformat(timespec="seconds"), "categories": cats, "counts": counts}
    if account_id.get():
        identity = accounts.get_account(account_id.get())
        entries.append(('identity.json', json.dumps({k:identity[k] for k in ('username','backup_verifier')}).encode()))
    entries.append(("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")))
    buf = _io.BytesIO()
    with _open_for_write(buf, "") as zf:
        for name, data in entries:
            zf.writestr(name, data)
    out = backups_dir / f"auto-{stamp}.zip"
    out.write_bytes(buf.getvalue())
    # 清理：只保留最近 10 份
    zips = sorted(backups_dir.glob("auto-*.zip"), key=lambda p: p.stat().st_mtime)
    for old in zips[:-10]:
        old.unlink()
    return {"file": out.name, "size": out.stat().st_size, "kept": min(len(zips) + 1, 10)}

"""Explicit team backup and organization-scoped operational endpoints."""
import asyncio
from typing import Literal
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from .. import team_backups as backups, team_operations as operations

router = APIRouter(prefix='/teams')

@router.get('/organizations/{org}/readiness')
async def readiness(org:str):
    from .. import collaboration, runtime_paths
    from ..deployment_checks import readiness as inspect
    def check():
        import sqlite3
        try:
            with operations.readonly(runtime_paths.ROOT_DATA_DIR/'teams.sqlite3') as db:
                db.row_factory=sqlite3.Row
                db.execute('PRAGMA query_only=ON')
                collaboration.member(db,org,'admin')
        except (sqlite3.Error,OSError):raise HTTPException(503,'团队权限存储暂不可用，请使用本机诊断检查') from None
        return inspect(runtime_paths.ROOT_DATA_DIR)
    value=await asyncio.to_thread(check)
    from fastapi.responses import JSONResponse
    return JSONResponse(value,status_code=200 if value['ready'] else 503,headers={'Cache-Control':'no-store'})


class Export(BaseModel):
    password: str = Field(min_length=10, max_length=128, repr=False)
    space_ids: list[str] = Field(default_factory=list, max_length=100)


class Restore(BaseModel):
    preview_id: str = Field(pattern=backups.ID)
    password: str = Field(min_length=10, max_length=128, repr=False)
    name: str = Field(min_length=1, max_length=80)
    confirmed: Literal[True]


def download(raw, name):
    return Response(raw, media_type='application/zip', headers={
        'Content-Disposition':f'attachment; filename="{name}"',
        'Cache-Control':'no-store', 'X-Content-Type-Options':'nosniff'})


@router.post('/organizations/{org}/backups/export')
async def export(org: str, req: Export):
    raw, manifest = await asyncio.to_thread(backups.export_archive, org, req.password, req.space_ids)
    return download(raw, 'team-backup-'+manifest['backup_id']+'.zip')


@router.post('/backups/preview')
async def preview(file: UploadFile = File(...), password: str = Form(..., min_length=10, max_length=128)):
    try:
        raw = await file.read(backups.MAX_TOTAL+1024*1024+1)
        if len(raw)>backups.MAX_TOTAL+1024*1024:
            raise HTTPException(413,'备份文件超过大小上限')
        return await asyncio.to_thread(backups.preview, raw, password)
    finally:
        await file.close()


@router.post('/backups/restore')
async def restore(req: Restore):
    return await asyncio.to_thread(backups.restore, req.preview_id, req.password, req.name)


@router.delete('/backups/previews/{token}')
async def discard(token: str):
    return await asyncio.to_thread(backups.discard, token)


@router.get('/organizations/{org}/diagnostics')
async def diagnostics(org: str):
    return await asyncio.to_thread(operations.snapshot, org)


@router.get('/organizations/{org}/diagnostics/export')
async def export_diagnostics(org: str):
    return download(await asyncio.to_thread(operations.export_diagnostics, org), 'team-diagnostics.zip')

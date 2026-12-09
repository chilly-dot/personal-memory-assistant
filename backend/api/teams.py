"""Team administration and explicit publishing; no implicit personal-data sharing."""
import asyncio
import io
from pathlib import Path
from typing import Literal
from urllib.parse import quote
import zipfile
import re
from xml.etree import ElementTree

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from .. import collaboration as store

router = APIRouter(prefix='/teams')


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r'.*\S.*')


class Invite(BaseModel):
    role: Literal['admin', 'editor', 'viewer'] = 'viewer'


class Join(BaseModel):
    token: str = Field(min_length=20, max_length=100)


class MemberRole(BaseModel):
    role: Literal['admin', 'editor', 'viewer']


class Target(BaseModel):
    account: str = Field(pattern=r'^[a-f0-9]{32}$')


class Document(BaseModel):
    title: str = Field(min_length=1, max_length=200, pattern=r'.*\S.*')
    body: str = Field(min_length=1, max_length=100000, pattern=r'[\s\S]*\S[\s\S]*')
    version: int | None = Field(default=None, ge=1)


class ShareMemory(BaseModel):
    memory_id: str = Field(min_length=1, max_length=100)


@router.get('')
def overview():
    return store.overview()


@router.post('/organizations', status_code=201)
def create_org(req: Name):
    return store.create_org(req.name.strip())


@router.post('/organizations/{org}/spaces', status_code=201)
def create_space(org: str, req: Name):
    return store.create_space(org, req.name.strip())


@router.get('/organizations/{org}/members')
def members(org: str):
    return {'members': store.members(org)}


@router.post('/organizations/{org}/invites')
def invite(org: str, req: Invite):
    return store.invite(org, req.role)


@router.delete('/organizations/{org}/invites')
def revoke_invites(org: str):
    store.revoke_invites(org)
    return {'ok': True}


@router.post('/join')
def join(req: Join):
    return store.join(req.token)


@router.patch('/organizations/{org}/members/{account}')
def change_role(org: str, account: str, req: MemberRole):
    store.change_member(org, account, req.role)
    return {'ok': True}


@router.delete('/organizations/{org}/members/{account}')
def remove_member(org: str, account: str):
    store.change_member(org, account, None)
    return {'ok': True}


@router.post('/organizations/{org}/transfer')
def transfer(org: str, req: Target):
    store.transfer(org, req.account)
    return {'ok': True}


@router.get('/organizations/{org}/audit')
def audit(org: str, before: int = Query(default=9223372036854775807, ge=1, le=9223372036854775807)):
    return {'events': store.audit_log(org, before)}


@router.get('/spaces/{space}/documents')
def documents(space: str):
    return {'documents': store.list_documents(space), 'limit': 200}


@router.post('/spaces/{space}/documents', status_code=201)
def publish(space: str, req: Document):
    return store.save_document(space, req.title.strip(), req.body)


@router.get('/documents/{identity}')
def read(identity: str):
    return store.read_document(identity)


@router.put('/documents/{identity}')
def update(identity: str, req: Document):
    old = store.read_document(identity)
    if req.version is None:
        raise HTTPException(422, '请提供正在编辑的资料版本')
    return store.save_document(old['space'], req.title.strip(), req.body, identity, req.version)


@router.delete('/documents/{identity}')
def remove(identity: str, version: int = Query(ge=1)):
    store.remove_document(identity, version)
    return {'ok': True}


@router.post('/spaces/{space}/share-memory', status_code=201)
async def share_memory(space: str, req: ShareMemory):
    store.access(space,'editor')
    from ..memory import semantic_memory
    item = next((v for v in await semantic_memory.list_all() if v.id == req.memory_id), None)
    if not item:
        raise HTTPException(404, '个人记忆不存在')
    # A deliberate text copy, without leaking private attachment URLs or metadata.
    return store.save_document(space, (getattr(item, 'title', '') or item.text[:60])[:200], item.text[:100000])


@router.post('/spaces/{space}/upload', status_code=201)
async def upload(space: str, file: UploadFile = File(...)):
    store.access(space,'editor')
    name = (file.filename or '资料').replace('\\', '/').split('/')[-1][:180]
    if Path(name).suffix.casefold() not in {'.pdf', '.docx', '.pptx', '.txt', '.md', '.csv'}:
        raise HTTPException(422, '支持 PDF、DOCX、PPTX、TXT、Markdown 和 CSV')
    raw = bytearray()
    while chunk := await file.read(65536):
        raw.extend(chunk)
        if len(raw) > 20*1024*1024:
            raise HTTPException(413, '共享文件不得超过 20 MB')
    content = bytes(raw)
    if Path(name).suffix.casefold() in {'.docx', '.pptx'}:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                if len(z.infolist()) > 3000 or sum(v.file_size for v in z.infolist()) > 80*1024*1024:
                    raise HTTPException(413, '文档展开后过大，请拆分再上传')
        except zipfile.BadZipFile:
            raise HTTPException(422, 'Office 文档格式无效') from None
    from .importer import _extract_text_bytes
    try:
        def extract():
            if name.casefold().endswith('.pptx'):
                with zipfile.ZipFile(io.BytesIO(content)) as z:
                    slides = sorted((p for p in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml', p)),
                                    key=lambda p: int(re.search(r'(\d+)\.xml', p)[1]))
                    return '\n'.join(' '.join(e.text or '' for e in ElementTree.fromstring(z.read(p)).iter()
                                             if e.tag.endswith('}t')) for p in slides)
            return _extract_text_bytes(name, content)
        text = await asyncio.to_thread(extract)
    except Exception:
        raise HTTPException(422, '无法解析该文件，请转换成文字版 PDF 或 TXT') from None
    if not text.strip():
        raise HTTPException(422, '资料没有可提取的文字，扫描件请先进行文字识别')
    row = store.save_document(space, name, text[:100000], file=(name, content))
    return row | {'text_truncated': len(text) > 100000}


@router.get('/files/{identity}/download')
def download(identity: str):
    row = store.download(identity)
    return Response(row['content'], media_type='application/octet-stream', headers={
        'Content-Disposition': "attachment; filename*=UTF-8''"+quote(row['name'], safe=''),
        'X-Content-Type-Options': 'nosniff'})


@router.get('/spaces/{space}/search')
def search(space: str, q: str = Query(min_length=1, max_length=400), k: int = Query(default=5, ge=1, le=20)):
    from ..team_retrieval import POLICY
    return {'results': store.search(space, q, k), 'strategy': POLICY}

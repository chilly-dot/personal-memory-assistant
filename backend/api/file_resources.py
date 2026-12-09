import asyncio

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse,Response

from .. import file_resources as files

router = APIRouter(prefix='/file-resources')


@router.get('')
async def listing(q: str = Query(default='',max_length=300), offset: int = Query(default=0,ge=0), limit: int = Query(default=30,ge=1,le=100)):
    return await asyncio.to_thread(files.listing,q,offset,limit)


@router.post('/refresh')
async def refresh():
    return await asyncio.to_thread(files.refresh_attachments)


@router.get('/{identity}')
async def detail(identity: str):
    try:
        row = files.get(identity)
    except ValueError as exc:
        raise HTTPException(404,str(exc)) from None
    from ..memory import semantic_memory
    from ..todos import todo_store
    from ..job_agent import TaskStore
    references = []
    if row['kind'] == 'attachment':
        for item in await semantic_memory.list_all():
            if any(a.file_id == row['locator'] for a in item.attachments):
                references.append({'kind':'memory','id':item.id,'title':item.metadata.get('title') or item.text[:60]})
        for item in todo_store.list('all'):
            if any(a.file_id == row['locator'] for a in item.attachments):
                references.append({'kind':'todo','id':item.id,'title':item.title})
    for task in await asyncio.to_thread(TaskStore().all):
        if any(f.get('resource_id') == identity for f in task.get('file_results',{}).values()) or (
            row['kind'] == 'attachment' and any(a.get('file_id') == row['locator'] for a in task.get('input',{}).get('attachments',[]))):
            references.append({'kind':'conversation','id':task['id'],'title':task.get('input',{}).get('text','')[:80]})
    return {**await asyncio.to_thread(files.public,row),'references':references,'versions':files.history(identity),
            'note':'关联从当前记忆、待办和对话重新核对；旧备份的索引可以重建'}


@router.post('/{identity}/fingerprint')
async def fingerprint(identity: str):
    try:
        return await asyncio.to_thread(files.fingerprint,identity)
    except (ValueError,OSError) as exc:
        raise HTTPException(409,str(exc)) from None


@router.get('/{identity}/download')
async def download(identity: str, version: int = Query(ge=1)):
    try:
        row = files.get(identity)
        if version != row['version'] or files.status(row) == 'changed':
            raise HTTPException(409,'文件版本已变化，请重新查找后下载')
        if files.status(row) != 'available':
            raise ValueError('原文件已删除、移动或授权已撤销')
        path = files.resolve(row)
    except (ValueError,OSError) as exc:
        raise HTTPException(404,str(exc)) from None
    return FileResponse(path,filename=row['filename'],media_type='application/octet-stream',headers={'X-Content-Type-Options':'nosniff'})


@router.get('/{identity}/preview')
async def preview(identity: str,version: int = Query(ge=1),sha256: str | None = Query(default=None,pattern=r'^[a-f0-9]{64}$')):
    try:
        row=files.get(identity)
        if version!=row['version'] or files.status(row)!='available':raise HTTPException(409,'引用文件版本已变化或不可访问')
        path=files.resolve(row)
        if path.suffix.lower()!='.pdf':raise HTTPException(415,'仅PDF支持原页预览，其他文件请查看定位片段或下载原件')
    except (ValueError,OSError) as exc:
        raise HTTPException(404,str(exc)) from None
    headers={'Content-Disposition':'inline','X-Content-Type-Options':'nosniff','Cache-Control':'no-store'}
    if sha256:
        from ..general_tools import read_bytes
        import hashlib
        try:raw=await asyncio.to_thread(read_bytes,path)
        except (ValueError,OSError):raise HTTPException(409,'引用文件暂时不可读取') from None
        if hashlib.sha256(raw).hexdigest()!=sha256:raise HTTPException(409,'引用文件内容已变化，请重新读取')
        # Serve the exact verified bytes, not a second filesystem read.
        return Response(raw,media_type='application/pdf',headers=headers)
    return FileResponse(path,media_type='application/pdf',headers=headers)

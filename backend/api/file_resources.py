import asyncio
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse,Response
from pydantic import BaseModel,ConfigDict,Field
from PIL import Image

from .. import file_resources as files

router = APIRouter(prefix='/file-resources')


class VersionInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    version: int=Field(ge=1)


class RenameInput(VersionInput):
    filename: str=Field(min_length=1,max_length=180)
    confirmed: Literal[True]


class AnalyzeInput(VersionInput):
    use_model: bool=True


class IndexInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    offset: int=Field(default=0,ge=0,le=20000)
    limit: int=Field(default=20,ge=1,le=40)


from ..file_search import FileSearchInput


@router.post('/search')
async def search(req: FileSearchInput):
    from ..file_search import search as search_files
    try:
        return await asyncio.to_thread(search_files,req.model_dump())
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from None


@router.post('/index')
async def index_history(req: IndexInput):
    from .. import file_metadata
    def run():
        with files.connection() as db:
            total=db.execute('SELECT COUNT(*) FROM resources').fetchone()[0]
            rows=[json.loads(r['body']) for r in db.execute('SELECT body FROM resources ORDER BY rowid LIMIT ? OFFSET ?',(req.limit,req.offset))]
        indexed=skipped=0
        for row in rows:
            try:file_metadata.index_local(row);indexed+=1
            except (ValueError,OSError):skipped+=1
        next_offset=req.offset+len(rows)
        return {'indexed':indexed,'skipped':skipped,'total':total,'next_offset':next_offset if next_offset<total else None,
                'model_calls':0,'note':'仅建立本地正文、拍摄日期和命名索引；图片内容分析需单独选择'}
    return await asyncio.to_thread(run)


@router.post('/{identity}/rename')
async def rename(identity: str,req: RenameInput):
    from ..file_metadata import rename as rename_file
    try:
        result=await asyncio.to_thread(rename_file,identity,req.filename,req.version)
    except ValueError as exc:raise HTTPException(409,str(exc)) from None
    except OSError:raise HTTPException(507,'改名操作未完成，请刷新核对名称；原文件仍保留') from None
    from ..events.bus import bus
    await bus.publish({'type':'file.updated','data':{'resource_id':identity},'summary':'文件名称已确认'})
    return result


@router.post('/{identity}/analyze')
async def analyze(identity: str,req: AnalyzeInput):
    try:
        row=files.get(identity)
        if row['version']!=req.version:raise ValueError('文件版本已变化，请刷新后分析')
        if not req.use_model:
            from ..file_metadata import index_local
            await asyncio.to_thread(index_local,row)
            return files.public(row)
        from ..file_vision import analyze as analyze_photo
        return await analyze_photo(identity,req.version)
    except ValueError as exc:raise HTTPException(409,str(exc)) from None
    except OSError:raise HTTPException(409,'原文件暂不可读取，请刷新后再试') from None
    except Exception as exc:
        from ..ai_governance import BudgetExceeded
        if isinstance(exc,BudgetExceeded):raise HTTPException(409,str(exc)) from None
        raise HTTPException(502,'图片分析暂未完成；原文件已保留，请核对视觉模型配置后重试') from None


@router.get('/{identity}/thumbnail')
async def thumbnail(identity: str,version: int=Query(ge=1)):
    from ..file_metadata import thumbnail as make_thumbnail
    try:
        row=files.get(identity)
        if row['version']!=version:raise HTTPException(409,'照片版本已变化，请刷新结果')
        raw=await asyncio.to_thread(make_thumbnail,row)
        return Response(raw,media_type='image/jpeg',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
    except (ValueError,OSError,Image.DecompressionBombError,Image.DecompressionBombWarning):
        raise HTTPException(404,'缩略图不可用，请下载原件或刷新结果') from None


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
    from ..agent_store import TaskStore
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

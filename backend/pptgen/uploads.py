"""Persistent material groups, appendable manual figures, and extraction progress."""
from __future__ import annotations
import asyncio
import hashlib
import io
from pathlib import Path
import uuid
from datetime import datetime
from PIL import Image
from fastapi import HTTPException
from .pipeline import _atomic_write_json
import json

DOCS={'.pdf','.docx','.txt','.md','.markdown','.csv'}
IMAGES={'.png','.jpg','.jpeg','.webp','.gif','.bmp'}
TASKS=set()
LOCKS={}

def read(path,default=None):
    try:return json.loads(path.read_text(encoding='utf8'))
    except (OSError,ValueError):return {} if default is None else default

def lock(udir):
    return LOCKS.setdefault(str(udir),asyncio.Lock())

def catalogue(udir):
    images=read(udir/'figure-manifest.json').get('images',[])
    return [im for im in images if (udir/'assets_extracted'/Path(im.get('file','')).name).is_file()]

def status(udir):
    state=read(udir/'upload-state.json')
    if state.get('status')=='processing' and str(udir) not in RUNNING:
        state.update(status='interrupted',phase='interrupted',message='服务已重启，素材处理已中断，请重新上传未处理的文件。')
    legacy=[{'name':f.name,'size':f.stat().st_size,'kind':'doc','chars':0}
            for f in sorted(udir.iterdir()) if f.is_file() and f.suffix.lower() in DOCS] if udir.is_dir() else []
    return {**state,'upload_id':udir.name,'files':state.get('files',legacy),'extracted_images':catalogue(udir),
            'revision':state.get('revision',0),'status':state.get('status','done')}

RUNNING=set()

def change(udir,**patch):
    value=read(udir/'upload-state.json')
    value.update(patch,updated_at=datetime.now().isoformat(timespec='seconds'))
    _atomic_write_json(udir/'upload-state.json',value)
    return value

def touch(udir):
    change(udir,revision=read(udir/'upload-state.json').get('revision',0)+1)

def require_ready(udir, *, must_exist=True):
    if must_exist and not udir.is_dir():
        raise HTTPException(404,'素材组不存在，请选择其他素材组或重新上传。')
    if status(udir)['status']=='processing':
        raise HTTPException(409,'素材仍在处理，请等待完成后再操作。')

def manual_image(raw,name):
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format not in ('PNG','JPEG','WEBP','GIF','BMP') or im.width*im.height>40_000_000:
                raise ValueError('图片格式或尺寸不支持')
            if min(im.size)<32:raise ValueError('图片尺寸过小')
            im.load();out=io.BytesIO();im.convert('RGBA' if 'A' in im.getbands() else 'RGB').save(out,format='PNG')
            data=out.getvalue();w,h=im.size
            if len(data)>30*1024*1024:raise ValueError('转换后的图片超过30MB')
    except (OSError,ValueError,Image.DecompressionBombError) as e:
        raise HTTPException(400,f'图片无法读取：{name}') from e
    return data,{'file':'manual-'+uuid.uuid4().hex[:12]+'.png','display_name':name,'source':name,
         'source_document':'','page':0,'figure_number':'','caption':'','kind':'manual_image',
         'width':w,'height':h,'sha256':hashlib.sha256(raw).hexdigest()}

async def receive(udir,files,background,extract_images, *, require_existing=False):
    async with lock(udir):
        require_ready(udir,must_exist=require_existing)
        old=read(udir/'upload-state.json');saved=list(status(udir)['files']);images=catalogue(udir)
        doc_hashes={}
        for entry in saved:
            path=udir/entry['name']
            if path.is_file() and path.suffix.lower() in DOCS:
                digest=entry.get('sha256') or await asyncio.to_thread(lambda p=path: hashlib.sha256(p.read_bytes()).hexdigest())
                doc_hashes[digest]=entry['name']
                entry['sha256']=digest
        duplicates=[]
        if len(files)>60:raise HTTPException(400,'一次最多导入10份文档与50张图片。')
        prepared=[];bytes_n=0;docs_n=imgs_n=0
        for f in files:
            name=Path((f.filename or '未命名').replace('\\','/')).name
            suffix=Path(name).suffix.lower()
            if suffix not in DOCS|IMAGES:continue
            raw=await f.read(30*1024*1024+1);await f.close()
            bytes_n+=len(raw)
            if len(raw)>30*1024*1024:raise HTTPException(413,f'文件超过30MB：{name}')
            if bytes_n>200*1024*1024:raise HTTPException(413,'每次导入总大小不能超过200MB。')
            docs_n+=suffix in DOCS;imgs_n+=suffix in IMAGES
            if docs_n>10 or imgs_n>50:raise HTTPException(400,'一次最多导入10份文档与50张图片。')
            if suffix in IMAGES:
                data,meta=await asyncio.to_thread(manual_image,raw,name)
                if any(i.get('sha256')==meta['sha256'] for i in images):
                    duplicates.append({'name':name,'kind':'image'});continue
                images.append(meta);prepared.append(('image',meta['file'],data,meta))
            else:
                digest=hashlib.sha256(raw).hexdigest()
                if digest in doc_hashes:
                    duplicates.append({'name':name,'kind':'doc','existing_name':doc_hashes[digest]});continue
                base=name;num=2;known={v['name'].casefold() for v in saved}
                while name.casefold() in known or (udir/name).exists():
                    name=f'{Path(base).stem}-{num}{Path(base).suffix}';num+=1
                entry={'name':name,'size':len(raw),'kind':'doc','chars':0,'sha256':digest}
                doc_hashes[digest]=name
                saved.append(entry);prepared.append(('doc',name,raw,entry))
        if not prepared:
            if duplicates:return {**status(udir),'duplicates':duplicates,'changed':False}
            raise HTTPException(400,'没有可导入的文档或图片。')
        if sum(im.get('kind')=='manual_image' for im in images)>100:
            raise HTTPException(400,'一个素材组最多保存100张手动截图，请先删除不用的图片。')
        docs=[f['name'] for f in saved if f.get('kind')=='doc']
        if len(docs)==1:
            for im in images:
                if im.get('kind')=='manual_image' and not im.get('source_document') and not im.get('source_document_removed'):
                    im['source_document']=docs[0]
        udir.mkdir(parents=True,exist_ok=True)
        for kind,name,data,meta in prepared:
            dest=udir/'assets_extracted' if kind=='image' else udir
            dest.mkdir(exist_ok=True);(dest/name).write_bytes(data)
        _atomic_write_json(udir/'figure-manifest.json',{'images':images})
        change(udir,status='processing',phase='received',pct=0,message='上传完成，准备提取正文',
               files=saved,warnings=[],revision=old.get('revision',0)+1,error=None)
        RUNNING.add(str(udir))
        pending=[(name,meta) for kind,name,data,meta in prepared if kind=='doc']
        if background:
            from ..accounts import track_task
            task=track_task(asyncio.create_task(process(udir,pending,extract_images)), "论文处理");TASKS.add(task);task.add_done_callback(TASKS.discard)
            return {**status(udir),'duplicates':duplicates,'changed':True}
        await process(udir,pending,extract_images)
        return {**status(udir),'duplicates':duplicates,'changed':True}


def delete_document(udir, name):
    """Caller holds the group lock; remove source text and automatic figures only."""
    require_ready(udir)
    if Path(name).name != name or '\\' in name or name in ('.','..'):
        raise HTTPException(400,'论文文件名不合法')
    current=status(udir)
    if not any(f['name']==name and f.get('kind')=='doc' for f in current['files']):
        raise HTTPException(404,'论文不存在')
    images=catalogue(udir);kept=[];removed=[]
    for im in images:
        if im.get('kind')!='manual_image' and (im.get('source')==name or im.get('source_document')==name):
            removed.append(im['file'])
        else:
            if im.get('kind')=='manual_image' and im.get('source_document')==name:
                im['source_document']=''
                im['source_document_removed']=True
                # This cached description may have used the deleted paper's context.
                for key in list(im):
                    if key.startswith('vision_'):im.pop(key)
            kept.append(im)
    cached=read(udir/'source-texts.json');cached.pop(name,None)
    _atomic_write_json(udir/'source-texts.json',cached)
    _atomic_write_json(udir/'figure-manifest.json',{'images':kept})
    (udir/name).unlink(missing_ok=True)
    for filename in removed:
        (udir/'assets_extracted'/Path(filename).name).unlink(missing_ok=True)
    change(udir,files=[f for f in current['files'] if f['name']!=name],
           warnings=[w for w in current.get('warnings',[]) if not w.startswith(name+'：')],
           revision=current['revision']+1)
    return {**status(udir),'removed_images':removed}

async def process(udir,pending,extract_images):
    from ..api.importer import _extract_text_bytes
    cached=read(udir/'source-texts.json');warnings=[]
    try:
        for i,(name,entry) in enumerate(pending):
            change(udir,phase='extract_text',pct=round(50*i/max(len(pending),1)),message=f'提取正文：{name}')
            try:
                text=await asyncio.to_thread(_extract_text_bytes,name,(udir/name).read_bytes())
            except Exception:text='';warnings.append(f'{name}：没有提取到正文，请核对是否为扫描文档。')
            if not text.strip():warnings.append(f'{name}：正文为空，可以补充文字版论文。')
            cached[name]=text;entry['chars']=len(text)
            state=read(udir/'upload-state.json')
            for f in state.get('files',[]):
                if f['name']==name:f['chars']=len(text)
            change(udir,files=state.get('files',[]))
        _atomic_write_json(udir/'source-texts.json',cached)
        for i,(name,entry) in enumerate(pending):
            change(udir,phase='extract_images',pct=50+round(45*i/max(len(pending),1)),message=f'检查论文插图：{name}')
            if Path(name).suffix.lower()=='.pdf':
                found=await asyncio.to_thread(extract_images,udir/name,udir/'assets_extracted',set())
                images=catalogue(udir);known={im['file'] for im in images}
                images.extend(im for im in found if im['file'] not in known)
                _atomic_write_json(udir/'figure-manifest.json',{'images':images})
                if not found:warnings.append(f'{name}：未可靠提取到论文图，可以导入手动截图。')
        change(udir,status='done',phase='done',pct=100,message='素材处理完成',warnings=warnings)
    except Exception:
        change(udir,status='failed',phase='failed',error='素材处理失败，请重新上传未处理的文档。',message='处理失败')
    finally:RUNNING.discard(str(udir))

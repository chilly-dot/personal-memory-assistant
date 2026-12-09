"""Image descriptions help select assets, never become scientific evidence."""
from __future__ import annotations
import asyncio,base64,hashlib,io
import httpx
from PIL import Image
from ..config import config
from ..llm.prompts import PPT_IMAGE_DESCRIPTION_PROMPT
from .spec import extract_json
from . import uploads


def preview_data(path):
    with Image.open(path) as im:
        im.load();im.thumbnail((1600,1600))
        if im.mode=='RGBA':
            bg=Image.new('RGB',im.size,'white');bg.paste(im,mask=im.getchannel('A'));im=bg
        else:im=im.convert('RGB')
        buf=io.BytesIO();im.save(buf,format='JPEG',quality=90)
    return 'data:image/jpeg;base64,'+base64.b64encode(buf.getvalue()).decode()


async def call_vision(cfg,data_url,prompt):
    if not all(cfg.get(k) for k in ('base_url','api_key','model')):
        raise RuntimeError('图片理解模型未配置')
    body={'model':cfg['model'],'messages':[{'role':'user','content':[
        {'type':'text','text':prompt},{'type':'image_url','image_url':{'url':data_url}}]}],
        'max_tokens':2048}
    if cfg['model'].startswith('qwen'):body['enable_thinking']=False
    if cfg['model'].startswith('deepseek'):body['thinking']={'type':'disabled'}
    from ..llm.transport import post_model_json
    r=await post_model_json(cfg['base_url'].rstrip('/')+'/chat/completions',headers={'Authorization':'Bearer '+cfg['api_key']},json=body,timeout=100)
    if r.status_code>=400:raise RuntimeError(f'图片理解接口返回HTTP {r.status_code}，请检查该型号是否支持图片输入')
    try:
        text=r.json()['choices'][0]['message']['content']
        if not isinstance(text,str) or not text.strip():raise ValueError()
        return text
    except (ValueError,KeyError,IndexError,TypeError):raise RuntimeError('图片理解模型没有返回可用内容')


async def describe_images(udir,selected,context):
    manual=[im for im in selected if im.get('kind')=='manual_image']
    if not manual:return []
    cfg=config.get_vision_cfg()
    if not all(cfg.get(k) for k in ('base_url','api_key','model')):
        return ['未配置图片理解模型，本次按截图文件名、图号和说明匹配，请在大纲核对配图。']
    signature=hashlib.sha256((cfg['base_url']+'|'+cfg['model']).encode()).hexdigest()[:16]
    errors=[];gate=asyncio.Semaphore(2)
    async def describe(im):
        if im.get('vision_signature')==signature and im.get('vision_description'):return
        async with gate:
            try:
                data=await asyncio.to_thread(preview_data,udir/'assets_extracted'/im['file'])
                obj=extract_json(await call_vision(cfg,data,PPT_IMAGE_DESCRIPTION_PROMPT.replace('{context}',context[:5000])))
                if not isinstance(obj,dict) or not str(obj.get('description','')).strip():raise ValueError('描述为空')
                im['vision_description']=str(obj['description'])[:200]
                im['vision_text']=str(obj.get('visible_text',''))[:600]
                keywords=obj.get('keywords')
                im['vision_keywords']=[str(k)[:40] for k in keywords[:8]] if isinstance(keywords,list) else []
                im['vision_figure_number']=str(obj.get('figure_number',''))[:20]
                im['vision_signature']=signature;im.pop('vision_error',None)
            except Exception:
                im['vision_error']='识别未成功，可填写图号和说明后继续匹配'
                errors.append(f'{im.get("display_name",im["file"])}：图片识别失败，使用手动说明匹配。')
    await asyncio.gather(*(describe(im) for im in manual))
    images=uploads.catalogue(udir);updates={im['file']:im for im in manual}
    for im in images:
        if im['file'] in updates:im.update(updates[im['file']])
    uploads._atomic_write_json(udir/'figure-manifest.json',{'images':images})
    return errors


def prefer_manual(slides,selected):
    """Replace an automatic figure only on an explicit matching figure/source."""
    lookup={im['file']:im for im in selected}
    for slide in slides:
        auto=lookup.get(slide.figure)
        if not auto or auto.get('kind')=='manual_image':continue
        number=str(auto.get('figure_number','')).strip()
        if not number:continue
        manual=next((im for im in selected if im.get('kind')=='manual_image'
                     and im.get('source_document')==auto.get('source')
                     and (im.get('figure_number') or im.get('vision_figure_number'))==number),None)
        if manual:slide.figure=manual['file']

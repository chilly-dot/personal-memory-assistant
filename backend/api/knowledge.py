from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field
from ..memory import semantic_memory
from ..memory import knowledge
from ..config import config
from ..memory import drag_merge

router=APIRouter(prefix='/memory')


from ..memory.evolution import Correction, ApplyCorrection
from ..preferences import Preference


@router.get('/preferences')
async def preferences_list():
    from ..preferences import listing, SCOPES
    return {'items': listing(), 'scopes': SCOPES}


@router.post('/preferences')
async def preference_create(value: Preference):
    from ..preferences import save
    try: return await save(value)
    except ValueError as exc: raise HTTPException(409, str(exc)) from None


@router.put('/preferences/{identity}')
async def preference_update(identity: str, value: Preference):
    from ..preferences import save
    try: return await save(value, identity)
    except ValueError as exc: raise HTTPException(409, str(exc)) from None


@router.delete('/preferences/{identity}')
async def preference_delete(identity: str):
    from ..preferences import listing
    from ..recycle_bin import move_memory
    if not any(r['id'] == identity for r in listing()): raise HTTPException(404, '偏好不存在')
    return await move_memory('semantic', 'long', identity)


@router.post('/corrections/{identity}/preview')
async def correction_preview(identity: str, value: Correction):
    from ..memory.evolution import preview
    try: return await preview(identity, value)
    except ValueError as exc: raise HTTPException(409, str(exc)) from None


@router.post('/corrections/{identity}/apply')
async def correction_apply(identity: str, value: ApplyCorrection):
    from ..memory.evolution import apply
    try: return await apply(identity, value)
    except ValueError as exc: raise HTTPException(409, str(exc)) from None


@router.get('/graph')
async def graph(focus:str='',category:str='',q:str='',limit:int=150):
    items=await semantic_memory.list_all()
    if category and category!='all': items=[it for it in items if it.category==category]
    if q: items=[it for it in items if q.casefold() in (it.text+' '+str(it.metadata.get('title',''))+' '+' '.join(it.tags)).casefold()]
    try: return knowledge.graph(items,focus,limit=max(10,min(250,limit)))
    except ValueError as exc: raise HTTPException(404,str(exc)) from None


class Preview(BaseModel):
    item_ids:list[str]=Field(default_factory=list,max_length=120)
    offset:int=Field(default=0,ge=0)


class Apply(BaseModel):
    group_ids:list[str]=Field(default_factory=list,max_length=40)


@router.post('/organize/preview')
async def preview(payload:Preview):
    cfg=config.get_llm_cfg()
    if not cfg.get('api_key') or not cfg.get('base_url'): raise HTTPException(400,'请先配置文字模型，再分析整理建议')
    try: return await knowledge.propose(payload.item_ids,payload.offset)
    except ValueError as exc: raise HTTPException(422,str(exc)) from None
    except Exception: raise HTTPException(502,'模型未能完成整理分析，记忆未修改，请稍后重试') from None


@router.post('/organize/{identity}/apply')
async def apply(identity:str,payload:Apply):
    try: return await knowledge.apply_plan(identity,payload.group_ids)
    except ValueError as exc: raise HTTPException(409,str(exc)) from None


class DragMerge(BaseModel):
    source_id: str = Field(min_length=1, max_length=100)
    target_id: str = Field(min_length=1, max_length=100)
    request_id: str = Field(min_length=32, max_length=36)
    source_updated_at: int = Field(ge=0)
    target_updated_at: int = Field(ge=0)


@router.post('/merge')
async def merge_cards(payload: DragMerge):
    cfg = config.get_llm_cfg()
    if not cfg.get('api_key') or not cfg.get('base_url'):
        raise HTTPException(400, '请先在设置中配置文字模型，再拖动合并记忆')
    try:
        return await drag_merge.merge(**payload.model_dump())
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    except Exception:
        raise HTTPException(502, '合并未能完成，请刷新记忆库核对状态后重试；原记录与来源均保留') from None


@router.post('/merge/{identity}/undo')
async def undo_merge(identity: str):
    try:
        return await drag_merge.undo(identity)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    except Exception:
        raise HTTPException(502, '撤销未能完成，请刷新记忆库核对状态后重试') from None

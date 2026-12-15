import json
from datetime import date
from fastapi import APIRouter,HTTPException
from fastapi.responses import Response
from ..routines import service,CreateTemplate,EditTemplate,Context,Start,start_assistant,KINDS

router=APIRouter(prefix='/routines')
def public(row):return {k:v for k,v in row.items() if k not in ('creation_hash','request_hash','ai_budget')}
def checked(fn,*args):
    try:return fn(*args)
    except KeyError:raise HTTPException(404,'模板、目标或执行记录不存在') from None
    except ValueError as exc:raise HTTPException(409,str(exc)) from None

@router.get('/templates')
def templates():return {'items':[public(r) for r in service.templates()],'step_kinds':KINDS}
@router.post('/templates',status_code=201)
def create(value:CreateTemplate):return public(checked(service.save,value.template,None,None,value.request_id))
@router.put('/templates/{identity}')
def edit(identity:str,value:EditTemplate):return public(checked(service.save,value.template,identity,value.expected_revision))
@router.post('/templates/{identity}/preview')
def preview(identity:str,value:Context):
    result=checked(service.preview,identity,value);result['template']=public(result['template']);return result
@router.post('/templates/{identity}/runs',status_code=201)
def start(identity:str,value:Start):return public(checked(service.start,identity,value))
@router.get('/review')
def review(end:date):return checked(service.review,end)
@router.get('/runs')
def runs():
    rows=service.db.read('assistant.routine.runs')
    return {'items':[{k:r[k] for k in ('id','template_id','template_revision','status','created_at','updated_at','context')}|{'name':r['template_snapshot']['name'],'steps':len(r['steps'])} for r in sorted(rows,key=lambda r:-r['created_at'])]}
@router.get('/runs/{identity}')
def detail(identity:str):return public(checked(service.observe,identity))
@router.post('/runs/{identity}/assistant')
async def assistant(identity:str):
    try:return public(await start_assistant(identity))
    except KeyError:raise HTTPException(404,'执行记录不存在') from None
    except ValueError as exc:raise HTTPException(409,str(exc)) from None
@router.get('/runs/{identity}/export')
def export(identity:str):
    row=checked(service.observe,identity)
    from ..routines import markdown_run
    text=markdown_run(row)
    return Response(text,media_type='text/markdown; charset=utf-8',headers={'Content-Disposition':'attachment; filename="routine-'+identity+'.md"','Cache-Control':'no-store'})

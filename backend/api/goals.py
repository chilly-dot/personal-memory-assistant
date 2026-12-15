from typing import Literal
from fastapi import APIRouter,HTTPException,Query
from ..goals import goals,CreateGoal,EditGoal,AcceptAction

router=APIRouter(prefix='/goals')

def public(row):return {k:v for k,v in row.items() if k not in ('receipts','creation_hash')}

def checked(call,*args):
    try:return call(*args)
    except KeyError:raise HTTPException(404,'目标不存在') from None
    except ValueError as exc:raise HTTPException(409,str(exc)) from None

@router.get('')
def listing(include_archived:bool=False):return {'items':[public(r) for r in goals.rows(include_archived)]}

@router.post('',status_code=201)
def create(value:CreateGoal):return public(checked(goals.create,value))

@router.get('/{identity}')
def detail(identity:str):
    result=checked(goals.detail,identity);result['goal']=public(result['goal']);return result

@router.put('/{identity}')
def edit(identity:str,value:EditGoal):return public(checked(goals.edit,identity,value))

@router.get('/{identity}/candidates')
def candidates(identity:str,kind:Literal['memory','todo','diet_day','career']='memory',q:str=Query(default='',max_length=200)):
    return checked(goals.candidates,identity,kind,q)

@router.post('/{identity}/actions',status_code=201)
def accept(identity:str,value:AcceptAction):
    result=checked(goals.accept,identity,value);result['goal']=public(result['goal']);return result

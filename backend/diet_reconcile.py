"""Atomic, reversible calorie corrections. Only nutrition snapshots are superseded."""
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from pydantic import Field

from . import diet_chat
from .diet import (ChatPortion, DietError, Input, Meal, JournalDate, diet_store as store,
                   meal_detail, now, portion_identity, same_portion, totals)


class Reference(Input):
    id: str = Field(pattern=r'^[\w:-]{1,80}$')
    revision: int = Field(ge=1,strict=True)


class Correction(Input):
    day: JournalDate
    meal: Meal
    scope: Literal['item','meal']
    entries: list[Reference] = Field(min_length=1,max_length=20)
    kcal: float = Field(gt=0,le=10000,allow_inf_nan=False,strict=True)


def invalid_label(row):
    food=row['food']
    return (not food.get('id') and meal_detail(row) is None
            and food['name'] not in ('整餐','套餐') and diet_chat.modifier_only(food['name']))


def select(db,refs,day,meal,*,parent=None):
    result=[]
    if len({ref.id for ref in refs})!=len(refs):
        raise DietError('请勿重复选择同一条记录')
    for ref in refs:
        row=store.one(db,'diet_entries',ref.id)
        if not row or row['day']!=day or row['meal']!=meal:
            raise DietError('未找到对应日期和餐次的记录',404)
        if row['status']!=('deleted' if parent else 'active') or row.get('superseded_by')!=parent:
            raise DietError('这餐已变化，请刷新后重新核对',409)
        store.check_revision(row,ref.revision)
        result.append(row)
    return result


def replacement(db,rows,scope,kcal):
    if scope=='item':
        if len(rows)!=1 or invalid_label(rows[0]) or meal_detail(rows[0]) is not None:
            raise DietError('单项修正只能选择一道实际菜品')
        row=rows[0]
        f=row['food']
        # Keep the amount and per-serving conversion, never change the linked favorite.
        scale=Decimal(str(row['amount'])) / (100 if row['unit']=='g' else 1)
        basis=float(Decimal(str(kcal))/scale)
        if basis>10000 or row['unit']=='g' and basis>1000:
            raise DietError('新热量超出当前份量的范围，请先核对份量')
        portion=ChatPortion(name=f['name'],restaurant=f.get('brand',''),amount=row['amount'],
                            unit=row['unit'],kcal=basis,declared=True,notes='本次修正的单项热量')
        item=store.resolve(db,portion,'manual')
        if row.get('reported'):item['reported']=row['reported']
        item['food'].update(serving_label=f.get('serving_label','份'),aliases=f.get('aliases',[]),
                            serving_grams=f.get('serving_grams'))
        return item
    pieces=[]
    brands=set()
    for row in rows:
        if invalid_label(row):continue
        f=row['food']
        if f.get('brand'):brands.add(f['brand'])
        detail=meal_detail(row)
        if detail is None:
            unit='克' if row['unit']=='g' else f.get('serving_label','份')
            detail=f"{row['amount']:g}{unit}{f['name']}"
        if detail:pieces.append(detail)
    if not pieces and not any(meal_detail(r) is not None for r in rows):
        raise DietError('请选择对应菜品，不能只选热量修饰词')
    if len(brands)>1:raise DietError('所选记录包含不同用餐地点，请分开修正')
    description='、'.join(dict.fromkeys(pieces))
    if len(description)>240:raise DietError('合计明细过长，请减少一次选择的菜品数量')
    portion=diet_chat.whole_meal('',next(iter(brands),''),kcal,description)
    return store.resolve(db,portion,'manual')


def check_outside(db,day,meal,skip,items):
    active=[r for r in store.rows(db,'diet_entries',day=day,status='active')
            if r['meal']==meal and r['id'] not in skip]
    store.check_meal_overlap(items,active)
    prior=[portion_identity(row) for row in active]
    if any(same_portion(portion_identity(item),key) for item in items for key in prior):
        raise DietError('与未选择的现有记录重复，请先核对',409)


def save_state(db,row,status,kind,parent=None):
    before=dict(row)
    row.update(status=status,revision=row['revision']+1,updated_at=now())
    if parent:row['superseded_by']=parent
    else:row.pop('superseded_by',None)
    store.put(db,'diet_entries',row)
    store.audit(db,kind,row['id'],before,row)


def correct(req):
    day=str(req.day)
    with store.transaction() as db:
        rows=select(db,req.entries,day,req.meal)
        item=replacement(db,rows,req.scope,req.kcal)
        check_outside(db,day,req.meal,{r['id'] for r in rows},[item])
        identity='entry_'+uuid4().hex
        for row in rows:save_state(db,row,'deleted','entry.superseded',identity)
        row=dict(item,id=identity,day=day,meal=req.meal,status='active',revision=1,
                 replaces=[dict(id=r['id'],revision=r['revision']) for r in rows],
                 created_at=now(),updated_at=now(),note='手动修正',draft_id=None)
        store.put(db,'diet_entries',row)
        store.audit(db,'entry.corrected',identity,after=row)
        return dict(id=identity,revision=1,before_kcal=totals(rows)['kcal'],after_kcal=item['totals']['kcal'])


def undo(identity,revision):
    with store.transaction() as db:
        current=store.one(db,'diet_entries',identity)
        if not current:raise DietError('找不到热量修正记录',404)
        store.check_revision(current,revision)
        if not current.get('replaces') or current['status']!='active':
            raise DietError('这次修正已撤销或发生变化',409)
        refs=[Reference.model_validate(ref) for ref in current['replaces']]
        rows=select(db,refs,current['day'],current['meal'],parent=identity)
        # Check against later additions without rejecting anomalies in the original snapshot.
        for row in rows:check_outside(db,current['day'],current['meal'],{identity},[row])
        current['correction_undone']=True
        save_state(db,current,'deleted','entry.correction_undone')
        for row in rows:save_state(db,row,'active','entry.reinstated')
        return dict(restored=len(rows),kcal=totals(rows)['kcal'])

"""Bounded, validated nutrition backup; immutable snapshots are restored together."""
import json
import re
from datetime import date
from .diet import (COLLECTIONS, NUTRIENTS, FoodInput, ProfileInput, WeightInput, PortionInput,
                   DayInput, DraftInput, DietError, diet_store, portion_totals, totals)


def export_bytes():
    with diet_store.transaction() as db:
        data={key:diet_store.rows(db,key,limit=100000) for key in COLLECTIONS}
    return json.dumps({'version':1,'collections':data},ensure_ascii=False,allow_nan=False).encode('utf-8'), sum(map(len,data.values()))


def validate(raw):
    if len(raw)>50*1024*1024: raise ValueError('饮食备份超过50MB')
    data=json.loads(raw)
    if data.get('version')!=1 or set(data.get('collections',{}))!=set(COLLECTIONS): raise ValueError('饮食备份格式无效')
    collections=data['collections']
    if any(not isinstance(rows,list) or len(rows)>100000 for rows in collections.values()): raise ValueError('饮食备份数量无效')
    def food(value):
        f={k:v for k,v in value.items() if k in FoodInput.model_fields}
        f['kcal']=value.get('kcal') if value.get('kcal') is not None else 0
        FoodInput.model_validate(f)
        if not isinstance(value.get('revision'),int) or value['revision']<1: raise ValueError('食物版本无效')
        if value.get('id') is not None and not re.fullmatch(r'[\w:-]{1,80}',value['id']): raise ValueError('食物标识无效')
        return value
    for key,rows in collections.items():
        ids=set()
        for row in rows:
            identity=row.get('id')
            if not isinstance(identity,str) or not re.fullmatch(r'[\w:-]{1,80}',identity) or identity in ids: raise ValueError('饮食ID无效或重复')
            ids.add(identity)
            if key=='diet_audit':
                if not isinstance(row.get('kind'),str) or len(row['kind'])>100: raise ValueError('审计记录格式无效')
                continue
            if not isinstance(row.get('revision'),int) or row['revision']<1: raise ValueError('饮食版本无效')
            if key=='diet_foods':
                FoodInput.model_validate({k:v for k,v in row.items() if k in FoodInput.model_fields})
                if row.get('status') not in ('active','archived'): raise ValueError('食物状态无效')
            elif key=='diet_profile':
                if identity!='profile': raise ValueError('个人资料标识无效')
                ProfileInput.model_validate({k:v for k,v in row.items() if k in ProfileInput.model_fields})
            else:
                date.fromisoformat(row['day'])
                if key in ('diet_weights','diet_days') and identity!=row['day']: raise ValueError('日期标识不一致')
                if key=='diet_weights':
                    WeightInput.model_validate({k:v for k,v in row.items() if k in WeightInput.model_fields})
                    if row['day']>date.today().isoformat(): raise ValueError('不能恢复未来实测体重')
                elif key=='diet_days':
                    DayInput(kind=row['kind'])
                    if row.get('target') is not None:
                        for k in NUTRIENTS:
                            value=row['target'][k]
                            if isinstance(value,bool) or not isinstance(value,(int,float)) or not 0<=value<=50000: raise ValueError('目标数值无效')
                elif key in ('diet_entries','diet_drafts'):
                    items=row['items'] if key=='diet_drafts' else [row]
                    if not 1<=len(items)<=20: raise ValueError('食物条目数量无效')
                    portions=[]
                    for item in items:
                        f=food(item['food'])
                        portion=PortionInput(name=f['name'],amount=item['amount'],unit=item['unit'],**{k:f.get(k) for k in NUTRIENTS})
                        if key=='diet_entries' and (portion.amount is None or f.get('kcal') is None): raise ValueError('已确认记录缺少用量或热量')
                        if item['totals']!=portion_totals(f,portion.amount,portion.unit): raise ValueError('食物快照计算不一致')
                        portions.append(portion)
                    DraftInput(day=row['day'],meal=row['meal'],items=portions,note=row.get('note',''))
                    allowed=('draft','confirmed','discarded') if key=='diet_drafts' else ('active','deleted')
                    if row.get('status') not in allowed: raise ValueError('记录状态无效')
                    if key=='diet_drafts':
                        if row['totals']!=totals(items): raise ValueError('草稿统计不一致')
                        if row.get('source_id') is not None and not re.fullmatch(r'diet-draft:[\w-]{8,80}',row['source_id']): raise ValueError('请求标识无效')
                        if row.get('origin') not in ('manual','ai','text') or len(row.get('raw_text',''))>16000: raise ValueError('草稿来源无效')
    entry_ids={row['id'] for row in collections['diet_entries']}
    for row in collections['diet_drafts']:
        if row['status']=='confirmed' and (not isinstance(row.get('entry_ids'),list) or not set(row['entry_ids'])<=entry_ids): raise ValueError('确认草稿缺少对应饮食记录')
    return collections


def restore(db, collections, mode):
    with diet_store.transaction():
        if mode=='replace':
            for key in COLLECTIONS: db.execute('DELETE FROM records WHERE collection=?',(key,))
        count=0
        for key,rows in collections.items():
            for row in rows:
                if diet_store.one(db,key,row['id']): continue
                if key=='diet_drafts' and row.get('source_id') and db.execute("SELECT 1 FROM records WHERE collection='diet_drafts' AND source_id=?",(row['source_id'],)).fetchone():
                    raise ValueError('草稿请求标识冲突，未恢复数据')
                diet_store.put(db,key,row);count+=1
        return count

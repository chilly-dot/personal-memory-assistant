"""Personal goals with live evidence, explicit links and transactional action receipts."""
from __future__ import annotations

import hashlib,json
from datetime import date
from typing import Literal,Annotated
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .persistence.core_store import CoreStore
from .memory.schema import now_ms
from .todos import TodoInput,TodoStore,local_now
from .proactive import digest,available_memory

COLLECTION='assistant.goals'
Kind=Literal['memory','todo','diet_day','career']
Status=Literal['active','paused','completed','archived']


class Link(BaseModel):
    model_config=ConfigDict(extra='forbid')
    kind:Kind
    id:str=Field(min_length=1,max_length=100)


class GoalInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    title:str=Field(min_length=1,max_length=120)
    description:str=Field(default='',max_length=1500)
    domain:Literal['general','work','learning','fitness','career']='general'
    due_on:str|None=None
    status:Status='active'
    links:list[Link]=Field(default_factory=list,max_length=100)

    @field_validator('title')
    @classmethod
    def title_required(cls,v):
        if not v.strip():raise ValueError('请填写目标名称')
        return v.strip()

    @field_validator('due_on')
    @classmethod
    def due_date(cls,v):
        if v is not None and date.fromisoformat(v).isoformat()!=v:raise ValueError('日期格式无效')
        return v

    @model_validator(mode='after')
    def unique_links(self):
        if len({(r.kind,r.id) for r in self.links})!=len(self.links):raise ValueError('关联资料重复')
        return self


class GoalRow(GoalInput):
    id:str=Field(pattern=r'^[a-f0-9]{32}$')
    revision:int=Field(ge=1)
    created_at:int=Field(ge=0)
    updated_at:int=Field(ge=0)
    creation_hash:str=Field(pattern=r'^[a-f0-9]{64}$')
    receipts:dict[Annotated[str,Field(pattern=r'^[a-f0-9]{32}$')], 'ActionReceipt']=Field(default_factory=dict,max_length=1000)


class ActionReceipt(BaseModel):
    model_config=ConfigDict(extra='forbid')
    hash:str=Field(pattern=r'^[a-f0-9]{64}$')
    todo_id:str=Field(pattern=r'^[a-f0-9]{32}$')


GoalRow.model_rebuild()


class CreateGoal(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:str=Field(pattern=r'^[a-f0-9]{32}$')
    goal:GoalInput


class EditGoal(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_revision:int=Field(ge=1)
    goal:GoalInput


class AcceptAction(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:str=Field(pattern=r'^[a-f0-9]{32}$')
    action_id:str=Field(pattern=r'^[a-f0-9]{64}$')
    expected_revision:int=Field(ge=1)
    todo:TodoInput


class GoalTodos(TodoStore):
    def __init__(self,db):
        super().__init__(db.root/'todos.json');self._db=db
    @property
    def database(self):return self._db


class GoalService:
    def __init__(self,root=None):self.db=CoreStore(root);self.todos=GoalTodos(self.db)

    def required(self,identity):
        rows=self.db.read_ids(COLLECTION,[identity])
        if not rows:raise KeyError('目标不存在')
        return rows[0]

    def rows(self,include_archived=False):
        rows=self.db.read(COLLECTION)
        return sorted([r for r in rows if include_archived or r['status']!='archived'],key=lambda r:(r['status']!='active',-r['updated_at']))

    def source(self,link,now=None):
        from .plugins import available
        pid={'diet_day':'diet','career':'career'}.get(link['kind'])
        if pid and not available(pid):return None
        now=now or local_now();kind,identity=link['kind'],link['id'];row=None;state='current';facts={}
        if kind in ('memory','todo'):
            rows=self.db.read_ids('semantic.long' if kind=='memory' else 'todos',[identity]);row=rows[0] if rows else None
            if row and kind=='memory':
                meta=row.get('metadata',{})
                if meta.get('preference'):return None
                state='current' if available_memory(row,now) else 'needs_review'
                title=meta.get('title') or row['text'][:80];quote=row['text'][:1800]
                # Access counters and importance are not factual source changes.
                version=digest([row['text'],row.get('event_time'),{k:meta.get(k) for k in ('title','sources','conflicts','valid_from','valid_to','merged_into','owner','archived')}])
            elif row:
                title=row['title'];quote=(title+'\n'+row.get('notes',''))[:1500];version=digest(row)
                facts={k:row.get(k) for k in ('status','due_at','priority','revision')}
                quote+='\n当前状态：'+('已完成' if row['status']=='completed' else '未完成')+'\n截止时间：'+str(row.get('due_at') or '未指定')
        elif kind=='diet_day':
            try:
                if date.fromisoformat(identity).isoformat()!=identity:return None
            except ValueError:return None
            entries=[r for r in self.db.read('diet_entries') if r.get('day')==identity and r.get('status')=='active']
            weights=self.db.read_ids('diet_weights',[identity])
            if entries or weights:
                from .diet import totals
                facts={'entries':len(entries),'totals':totals(entries) if entries else None,'weight_kg':weights[0]['weight_kg'] if weights else None}
                row=facts;title=identity+' 饮食与实测体重'
                quote=f"{identity}：已确认饮食 {len(entries)} 项；实测体重 "+(str(facts['weight_kg'])+' kg' if weights else '未记录')+'。未记录不代表未进食，记录热量不代表完整摄入。'
                if entries:
                    calorie=facts['totals']['kcal'];missing=facts['totals']['kcal_missing']
                    quote+='\n已记录热量：'+(str(calorie)+' 千卡' if calorie is not None else '未填写')+f'；{missing} 项热量未填写。'
                version=digest([entries,weights])
        else:
            from .agent_store import TaskStore
            # Explicit-root services are used in isolated data tests as well.
            row=TaskStore(self.db.root/'agents'/'tasks.sqlite3').get(identity)
            if row and row.get('kind')!='career':row=None
            if row:
                title=row['input']['title'];facts={'preparation_status':row['status'],'linked_resume_versions':len(row.get('resume_ids',[]))}
                quote=title+'：求职准备状态 '+row['status']+'；关联简历版本 '+str(facts['linked_resume_versions'])+'。准备记录不代表已投递或已录用。'
                version=digest([row['input'],row['status'],row.get('resume_ids'),row.get('job_ids'),row.get('interview_ids')])
        if row is None:return None
        return {'kind':kind,'id':identity,'title':title,'quote':quote,'version':version,'state':state,'facts':facts,
                'view':{'memory':'library','todo':'todos','diet_day':'diet','career':'career'}[kind]}

    def validate_links(self,links):
        for link in links:
            if not self.source(link):raise ValueError('部分关联资料不存在或不属于当前账号，请重新选择')

    def create(self,value:CreateGoal):
        payload=value.goal.model_dump(mode='json');signature=digest(payload)
        with self.db.transaction():
            rows=self.db.read(COLLECTION);old=next((r for r in rows if r['id']==value.request_id),None)
            if old:
                if old['creation_hash']!=signature:raise ValueError('该创建标识对应其他内容，请核对已有目标')
                return old
            if len(rows)>=100:raise ValueError('当前最多保留100个目标（含归档），已达到上限')
            self.validate_links(payload['links']);stamp=now_ms()
            row=GoalRow(**payload,id=value.request_id,revision=1,created_at=stamp,updated_at=stamp,creation_hash=signature).model_dump(mode='json')
            self.db.replace(COLLECTION,[*rows,row]);return row

    def edit(self,identity,value:EditGoal):
        with self.db.transaction():
            before=self.required(identity)
            if before['revision']!=value.expected_revision:raise ValueError('目标已在其他窗口更新，请保留草稿并重新读取')
            payload=value.goal.model_dump(mode='json')
            # Existing missing links can be removed or retained; new links must exist.
            old={(r['kind'],r['id']) for r in before['links']}
            self.validate_links([r for r in payload['links'] if (r['kind'],r['id']) not in old])
            row={**before,**payload,'revision':before['revision']+1,'updated_at':max(now_ms(),before['updated_at']+1)}
            self.db.replace(COLLECTION,[row if r['id']==identity else r for r in self.db.read(COLLECTION)]);return row

    def detail(self,identity):
        with self.db.transaction():
            goal=self.required(identity);evidence=[]
            for link in goal['links']:
                evidence.append(self.source(link) or {**link,'title':'关联记录已删除或不可访问','state':'missing','quote':'请重新核对或移除关联。','facts':{}})
            todos=[r for r in evidence if r['kind']=='todo' and r['state']=='current']
            missing=sum(r['kind']=='todo' and r['state']=='missing' for r in evidence)
            completed=sum(r['facts'].get('status')=='completed' for r in todos)
            progress={'completed_todos':completed,'existing_todos':len(todos),'missing_todos':missing,
                      'ratio':completed/len(todos) if todos and not missing else None,'label':'关联待办完成情况，不代表目标已完成'}
            pending=[r for r in todos if r['facts'].get('status')=='pending']
            actions=[]
            if goal['status']=='active' and not pending and all(r['state']=='current' for r in evidence):
                usable=[r for r in evidence if r['state']=='current' and r['kind']=='memory']
                if usable:
                    source=usable[0];action_id=digest([goal['id'],goal['revision'],[(r['kind'],r['id'],r['state'],r.get('version')) for r in evidence],'review-next-step'])
                    actions=[{'id':action_id,'title':'把目标落实为一个可检查的小步骤','reason':'当前没有关联的未完成待办，可依据这条已关联记忆核对下一步。',
                              'evidence':[source],'draft':{'title':('核对下一步：'+goal['title'])[:180],
                                  'notes':('目标：'+goal['title']+'\n关联依据：'+source['quote']+'\n请核对要求并确定一个可检查的小步骤。')[:2000],
                                  'due_at':None,'priority':'normal','repeat':'none'}}]
            return {'goal':goal,'evidence':evidence,'progress':progress,'actions':actions,
                    'next_todos':pending,'needs_review':sum(r['state']!='current' for r in evidence),
                    'note':'仅依据手动关联记录；目标完成状态由你确认。候选建议不会自动执行。'}

    def candidates(self,identity,kind,query=''):
        from .plugins import available
        if kind in ('diet_day','career') and not available('career' if kind=='career' else 'diet'):return []
        self.required(identity)
        if kind in ('memory','todo'):ids=[r['id'] for r in self.db.read('semantic.long' if kind=='memory' else 'todos')]
        elif kind=='diet_day':ids=sorted({r['day'] for k in ('diet_entries','diet_weights') for r in self.db.read(k) if r.get('status','active')=='active'},reverse=True)
        else:
            from .agent_store import TaskStore
            ids=[r['id'] for r in TaskStore(self.db.root/'agents'/'tasks.sqlite3').all() if r.get('kind')=='career']
        result=[]
        for key in ids:
            row=self.source({'kind':kind,'id':key})
            if row and (not query or query.casefold() in (row['title']+' '+row['quote']).casefold()):result.append(row)
            if len(result)>=51:break
        return {'items':result[:50],'has_more':len(result)>50,'note':'最多展示50项；可输入关键词缩小范围。'}

    def accept(self,identity,value:AcceptAction):
        if value.todo.attachments:raise ValueError('请在待办页面添加附件')
        signature=digest(value.model_dump(mode='json'))
        with self.todos.lock,self.db.transaction():
            goal=self.required(identity);receipt=goal.get('receipts',{}).get(value.request_id)
            if receipt:
                if receipt['hash']!=signature:raise ValueError('原提交对应其他内容，请核对已创建待办')
                item=self.todos.get(receipt['todo_id'])
                if not item:raise ValueError('原待办已删除，不能自动重新创建')
                return {'todo':item.model_dump(mode='json'),'goal':goal,'created':False}
            if goal['revision']!=value.expected_revision:raise ValueError('目标已更新，请重新查看建议')
            detail=self.detail(identity)
            if not any(a['id']==value.action_id for a in detail['actions']):raise ValueError('建议依据已变化或已不适用，请重新查看')
            if len(goal.get('receipts',{}))>=1000:raise ValueError('本目标操作记录已满，请手动管理待办')
            item=self.todos.create(value.todo,source_id='goal:'+identity+':'+value.action_id)
            if len(goal['links'])>=100:raise ValueError('本目标关联已满，请先移除不需要的关联')
            goal['links']=[*goal['links'],{'kind':'todo','id':item.id}]
            goal['receipts'][value.request_id]={'hash':signature,'todo_id':item.id}
            goal.update(revision=goal['revision']+1,updated_at=max(now_ms(),goal['updated_at']+1))
            self.db.replace(COLLECTION,[goal if r['id']==identity else r for r in self.db.read(COLLECTION)])
            return {'todo':item.model_dump(mode='json'),'goal':goal,'created':True}


def validate_backup(raw):
    if len(raw)>25*1024*1024:raise ValueError('目标备份过大')
    rows=json.loads(raw)
    if not isinstance(rows,list) or len(rows)>100:raise ValueError('目标备份数量无效')
    rows=[GoalRow.model_validate(r).model_dump(mode='json') for r in rows]
    if len({r['id'] for r in rows})!=len(rows):raise ValueError('目标标识重复')
    return rows


from .runtime_paths import ScopedProxy
goals=ScopedProxy(GoalService)

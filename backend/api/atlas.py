"""Account-local graph of explicit links. Topic hubs avoid quadratic tag fan-out."""
from collections import deque
from hashlib import sha256
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from .. import plugins
from ..goals import COLLECTION
from ..persistence.core_store import CoreStore
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/atlas')


class Empty(BaseModel):
    model_config = ConfigDict(extra='forbid')


def graph(agent=False):
    meetings = 'minutes' in plugins.shared_sources('atlas',agent=agent)
    if meetings:
        plugins.require('minutes')
        from .minutes import BOOK, linked
    store = CoreStore()
    with store.transaction():
        memories = store.read('semantic.long')
        todos = {r['id']:r for r in store.read('todos')}
        goals = store.read(COLLECTION)
        minutes = store.read(BOOK) if meetings else []
    nodes, edges = {}, {}

    def add(key,kind,title,detail=''):
        nodes[key] = dict(id=key,kind=kind,title=title[:120],detail=detail[:800])
        edges.setdefault(key,{})

    def link(a,b,why):
        if a in nodes and b in nodes and a!=b:
            edges[a][b] = edges[b][a] = why

    def files(key,row):
        for f in row.get('attachments',[]):
            fid = 'f:'+f['file_id']
            add(fid,'附件',f['filename'])
            link(key,fid,'所附文件')

    for r in memories:
        meta = r.get('metadata') or {}
        if any(meta.get(k) for k in ('archived','merged_into','preference')):
            continue
        key = 'm:'+r['id']
        add(key,'记忆',str(meta.get('title') or r['text'][:70] or '未命名记忆'),r['text'])
        files(key,r)
        for tag in r.get('tags',[]):
            label = tag.strip()
            if not label:
                continue
            hub = 's:'+sha256(label.casefold().encode()).hexdigest()
            add(hub,'标签',label)
            link(key,hub,'记忆标签')
    for tid,t in todos.items():
        key = 't:'+tid
        add(key,'待办',t['title'],'已完成' if t['status']=='completed' else '未完成')
        link(key,'m:'+str(t.get('memory_id') or ''),'待办关联记忆')
        files(key,t)
    for g in goals:
        if g['status']=='archived':
            continue
        key = 'g:'+g['id']
        add(key,'目标',g['title'],g['description'])
        for item in g['links']:
            if item['kind'] in ('memory','todo'):
                link(key,('m:' if item['kind']=='memory' else 't:')+item['id'],'目标关联')
    for r in minutes:
        if not r['archived']:
            key = 'c:'+r['id']
            add(key,'会议',r['title'],r['day'])
            for task in linked(r,todos).values():
                link(key,'t:'+task['id'],'会议行动项')
    for k,v in nodes.items():
        v['degree'] = len(edges[k])
    totals = dict(nodes=len(nodes),links=sum(map(len,edges.values()))//2,
                  isolated=sum(not e for e in edges.values()),meetings=meetings)
    return nodes,edges,totals


def shortest(edges,start,target):
    parents = {start:None}
    todo = deque([start])
    while todo and target not in parents:
        current = todo.popleft()
        for other in edges[current]:
            if other not in parents:
                parents[other] = current
                todo.append(other)
    if target not in parents:
        return []
    chain = []
    while target is not None:
        chain.append(target)
        target = parents[target]
    return chain[::-1]


@router.get('')
def listing(q: str=Query('',max_length=120), focus: str=Query('',max_length=160),
            target: str=Query('',max_length=160), offset: int=Query(0,ge=0),
            kind: Literal['','记忆','目标','待办','会议','附件','标签']=''):
    nodes,edges,totals = graph()
    def brief(k,why=''):
        return {**{f:nodes[k][f] for f in ('id','title','kind','degree')},'why':why}

    term = q.strip().casefold()
    found = [k for k,n in nodes.items() if (not kind or n['kind']==kind)
             and term in (n['title']+' '+n['detail']).casefold()]
    found.sort(key=lambda k:(term not in nodes[k]['title'].casefold(),-nodes[k]['degree'],nodes[k]['title']))
    current = focus if focus in nodes else next(iter(found),None)
    neighbors = sorted(edges.get(current,{}),key=lambda k:-nodes[k]['degree'])
    chain = shortest(edges,current,target) if focus in nodes and target in nodes else []
    return dict(totals=totals,items=[brief(k) for k in found[offset:offset+20]],total=len(found),
                focus=nodes.get(current),target=brief(target) if target in nodes and focus in nodes else None,
                neighbors=[brief(k,edges[current][k]) for k in neighbors[:8]],
                path=[brief(k,edges[chain[i-1]][k] if i else '') for i,k in enumerate(chain)])


def register(registry):
    async def read(task,args):
        return graph(agent=True)[2]
    registry.register(ToolSpec('atlas_counts','统计知识图谱节点、关系和孤立记录数量，不返回内容',Empty,'read',read))

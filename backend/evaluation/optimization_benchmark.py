"""V3 paired benchmark. Synthetic data only; preserves the V2 baseline artifacts.

Run workers in separate processes with --source-root selecting the old snapshot
or current checkout. Both execute actual production functions using identical
cached provider vectors. No generation or real account writes are performed.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'build/rag-optimization-v3'
OLD=ROOT/'build/rag-ranking-evaluation-v2-complete'
KS=(1,3,5,10,20,50)


def sha(value):return hashlib.sha256(value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
def save(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def load(path):return json.loads(path.read_text(encoding='utf-8'))


def check_data():
    frozen=load(BASE/'dataset-frozen.json')
    for name,value in frozen.items():
        path=(ROOT/'backend/evaluation/optimization_dataset.py' if name=='generator_sha256' else ROOT/'backend/evaluation/optimization_confirmation_dataset.py' if name=='confirmation_generator_sha256' else BASE/(name+'.json') if name in ('development','prospective') else BASE/name)
        if sha(path.read_bytes())!=value:raise ValueError('Frozen dataset changed: '+name)


async def embed():
    from backend.evaluation import ranking_benchmark as b
    check_data();texts=[]
    for split in ('development','prospective','confirmation'):
        if not (BASE/(split+'.json')).exists():continue
        for arm in ('low','high'):
            texts.extend(json.loads(line)['text'] for line in (BASE/f'{split}-semantic-{arm}.jsonl').read_text(encoding='utf-8').splitlines())
        texts.extend(q['query'] for q in load(BASE/(split+'.json'))['queries'] if q['memory']=='semantic')
    texts=list(dict.fromkeys(texts))
    output=BASE/'embedding-cache';output.mkdir(exist_ok=True)
    save(output/'dataset.json',{'name':'new independent splits'})
    save(output/'frozen.json',{'embedding':load(OLD/'frozen.json')['embedding']})
    with patch.object(b,'embedding_texts',lambda _:texts):await b.embed(output,batch_size=32,concurrency=3)


def vectors_for():
    import numpy as np
    values={}
    for path in (OLD/'embeddings.sqlite3',BASE/'embedding-cache/embeddings.sqlite3'):
        with sqlite3.connect(f'file:{path.as_posix()}?mode=ro',uri=True) as db:
            for key,blob in db.execute('SELECT text_sha,vector FROM vectors'):values[key]=np.frombuffer(blob,dtype=np.float32)
    return values


def documents(split,memory,size,arm):
    if split=='original':
        # Filter the saved maximum corpus using the frozen generator's nested IDs.
        from backend.evaluation.ranking_dataset import corpus
        bench=load(OLD/'dataset.json');wanted={r['id'] for r in corpus(bench,memory,size,arm)}
        path=OLD/f'documents-{memory}-{arm}.jsonl'
    else:
        bench=load(BASE/(split+'.json'));wanted={r['id'] for r in bench[memory+'_core']}
        wanted.update(f'{split}-{memory}-{arm}-{i}' for i in range(size-100))
        path=BASE/f'{split}-{memory}-{arm}.jsonl'
    return [r for line in path.read_text(encoding='utf-8').splitlines() if (r:=json.loads(line))['id'] in wanted]


async def worker(args):
    import numpy as np
    from backend import conversation_agent as agent
    from backend.llm.client import llm_client
    from backend.memory.semantic import SemanticMemory
    from backend.memory.episodic import EpisodicMemory
    from backend.memory.working import WorkingMemory
    from backend.memory.retriever import Retriever,_is_aggregation,_detect_hints
    from backend.memory.importance import score_item
    from backend.memory.schema import MemoryItem
    from backend.persistence.vector_store import VectorStore
    import backend.memory.semantic as smodule
    from backend.evaluation.ranking_metrics import score
    check_data();vectors=vectors_for()
    production={str(p.relative_to(Path(args.source_root))):sha(p.read_bytes()) for p in (Path(args.source_root)/'backend').rglob('*.py')
                if not any(s in p.parts for s in ('tests','evaluation','.venv','data','__pycache__'))}
    config={'source':production,'data':load(BASE/'dataset-frozen.json'),'variant':args.variant,'split':args.split,
            'scales':args.scales,'arms':args.arms,'sample':args.sample,'timing_only':args.timing_only,'evaluator_sha256':sha(Path(__file__).read_bytes())}
    out=BASE/args.variant/args.split;out.mkdir(parents=True,exist_ok=True)
    manifest=out/'frozen.json'
    if manifest.exists() and load(manifest)!=config:raise ValueError('Source/data differ from frozen run; use a new --variant')
    save(manifest,config)
    bench=load(OLD/'dataset.json' if args.split=='original' else BASE/(args.split+'.json'))
    async def cached(text):
        v=vectors[sha(text.encode())];return v.tolist(),len(v)
    async def disabled(text):return None,0
    for arm in args.arms.split(','):
      for size in map(int,args.scales.split(',')):
       for memory in ('semantic','episodic'):
        target=out/f'{memory}-{arm}-{size}.jsonl';done=target.with_suffix('.done.json')
        if done.exists() and load(done)['sha256']==sha(target.read_bytes()):continue
        rows=documents(args.split,memory,size,arm)
        items=[MemoryItem(memory_type=memory,storage_tier='long' if memory=='semantic' else 'mid',**r) for r in rows]
        for it in items:score_item(it)
        sm,em=SemanticMemory(),EpisodicMemory();sm._items=items if memory=='semantic' else [];em._items=items if memory=='episodic' else []
        retriever=Retriever();retriever.semantic=sm;retriever.episodic=em;retriever.working=WorkingMemory()
        store=VectorStore()
        if memory=='semantic':
            store.vectors=np.stack([vectors[sha(it.text.encode())] for it in items]);store.index={'ids':[it.id for it in items]}
            for i,it in enumerate(items):it.vector_id=i
            store.search(vectors[sha(next(q['query'] for q in bench['queries'] if q['memory']==memory).encode())].tolist())
        selected=[q for q in bench['queries'] if q['memory']==memory]
        if args.sample:selected=selected[::max(1,len(selected)//args.sample)][:args.sample]
        # Warm only the index, then clear query memoization before EACH timed call.
        warm_start=time.perf_counter()
        if hasattr(smodule,'index_for'):smodule.index_for(sm)
        if memory=='episodic':await em.read('索引预热探针',1)
        index_warmup_ms=(time.perf_counter()-warm_start)*1000
        print(f'{args.variant}/{args.split}/{memory}/{arm}/{size} n={len(selected)}',flush=True)
        text_by_id={it.id:it.text for it in items}
        with patch.object(llm_client,'embed',side_effect=cached),patch.object(smodule,'vector_store',store),patch.object(agent,'semantic_memory',sm),target.open('w',encoding='utf-8') as f:
            def emit(q,stage,ids,k=None,ms=None,texts=None,details=None):
                gold=q['grades'];texts=texts if texts is not None else text_by_id;groups=q['required_evidence'];values=q['required_values']
                retained='\n'.join(texts.get(key,'') for key in ids)
                evidence=sum(bool(set(g)&set(ids)) for g in groups)/len(groups) if groups else None
                fields=sum(v in retained for v in values)/len(values) if values else None
                row=dict(query_id=q['id'],memory=memory,kind=q['kind'],cluster=q['cluster'],noise=arm,size=size,stage=stage,k=k,ids=ids,ms=ms,
                    metrics=score(ids,gold,k) if k else None,strict_metrics=score(ids,gold,k,2) if k else None,
                    context_recall=len(set(ids)&gold.keys())/len(gold) if gold else None,
                    evidence_group_recall=evidence,literal_fact_recall=fields,
                    automatic_sufficiency=(evidence==1 and (fields==1 or not values)) if gold else None,
                    unanswerable=not bool(gold),human_context_sufficient=None,details=details or {})
                if k is None:
                    row['retained_texts']={key:texts.get(key,'') for key in ids}
                    row['details']['context_chars']=len(retained)
                    row['details']['rendered_sha256']=sha(row['retained_texts'])
                f.write(json.dumps(row,ensure_ascii=False)+'\n')
            for q in selected:
                query=q['query'];mem=sm if memory=='semantic' else em
                if args.timing_only:
                    if hasattr(mem,'_retrieval_cache'):mem._retrieval_cache={}
                    start=time.perf_counter();result=await mem.read(query,5);elapsed=(time.perf_counter()-start)*1000
                    emit(q,'production_ranked',[it.id for it in result],5,elapsed)
                    continue
                for k in KS:
                    if hasattr(mem,'_retrieval_cache'):mem._retrieval_cache={}
                    start=time.perf_counter();result=await mem.read(query,k);elapsed=(time.perf_counter()-start)*1000
                    emit(q,'production_ranked',[it.id for it in result],k,elapsed)
                if memory=='semantic':
                    with patch.object(llm_client,'embed',side_effect=disabled):fallback=await sm.read(query,50)
                    for k in KS:emit(q,'keyword_fallback',[it.id for it in fallback[:k]],k)
                    task={'input':{'text':query},'sources':{}}
                    result=await agent.execute(task,'search_memory',{'query':query});page=result['items']
                    emit(q,'tool_context',[r['id'] for r in page],texts={r['id']:r['text'] for r in page},details={k:v for k,v in result.items() if k!='items'})
                recalled=await retriever.recall(query,4);messages=await retriever.build_messages(query,recalled,broad=_is_aggregation(query),hinted=_detect_hints(query))
                label='S' if memory=='semantic' else 'E';rendered=[line[len(f'- [{label}] '):] for line in messages[0]['content'].splitlines() if line.startswith(f'- [{label}] ')]
                ids=[];textmap={}
                for line in rendered:
                    matches=[it for it in recalled[memory] if line.startswith(it.text)]
                    if not matches:matches=[it for it in recalled[memory] if line.startswith(it.text[:100])]
                    if not matches:raise ValueError('Cannot identify actual prompt source')
                    item=max(matches,key=lambda it:len(it.text));ids.append(item.id);textmap[item.id]=line
                emit(q,'legacy_prompt',ids,texts=textmap,details={'prompt_chars':sum(len(m['content']) for m in messages),'budget_warning':'上下文预算限制' in messages[0]['content']})
        save(done,{'sha256':sha(target.read_bytes()),'queries':len(selected),'source_sha256':sha(production),
                   'index_warmup_ms':index_warmup_ms,'timing_scope':'local warm index, clear ranking cache before each K; excludes embedding network and generation'})
    after={str(p.relative_to(Path(args.source_root))):sha(p.read_bytes()) for p in (Path(args.source_root)/'backend').rglob('*.py') if not any(s in p.parts for s in ('tests','evaluation','.venv','data','__pycache__'))}
    if after!=production:raise ValueError('Production changed during run')
    save(out/'completed.json',{'source_unchanged':True,'dataset_unchanged':True})


def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=('embed','run'));p.add_argument('--source-root',default=str(ROOT));p.add_argument('--variant',default='optimized')
    p.add_argument('--split',default='development',choices=('development','prospective','confirmation','original'));p.add_argument('--scales',default='100,1000,5000,10000');p.add_argument('--arms',default='low,high');p.add_argument('--sample',type=int,default=0)
    p.add_argument('--timing-only',action='store_true');args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='pm-rag-v3-') as tmp:
        os.environ['PM_DATA_DIR']=tmp;os.environ['PM_SKILLS_DIR']=tmp+'/skills'
        if args.action=='run':
            # Select snapshot production, but use this evaluator and original
            # frozen dataset code. No old source file is rewritten.
            import backend
            backend.__path__=[str(Path(args.source_root)/'backend'),str(ROOT/'backend')]
        asyncio.run(embed() if args.action=='embed' else worker(args))


if __name__=='__main__':main()

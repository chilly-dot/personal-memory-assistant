"""Run with python -m backend.evaluation.rag --help. No production writes."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import statistics
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from .fixtures import dataset


def ranking_metrics(ids, relevant, k):
    """Binary qrels; P@k always divides by k, including short result lists."""
    relevant=set(relevant)
    if not relevant:
        return None  # Unanswerable queries have separate evidence-rejection metrics.
    ranked=list(dict.fromkeys(ids))[:k]
    hits=[int(i in relevant) for i in ranked]
    found=sum(hits)
    dcg=sum(v/math.log2(i+2) for i,v in enumerate(hits))
    ideal=sum(1/math.log2(i+2) for i in range(min(k,len(relevant))))
    return {'hit':float(found>0),'recall':found/len(relevant),'precision':found/k,
            'rr':next((1/(i+1) for i,v in enumerate(hits) if v),0.0),'ndcg':dcg/ideal}


def distribution(values):
    import numpy as np
    return {'n':len(values),'mean':statistics.mean(values),'p50':float(np.percentile(values,50)),
            'p95':float(np.percentile(values,95))} if values else None


def aggregate(rows, k):
    scored=[ranking_metrics(r['ids'],r['relevant'],k) for r in rows]
    scored=[r for r in scored if r is not None]
    metrics={name:statistics.mean(r[name] for r in scored) for name in scored[0]} if scored else {}
    return {'n':len(scored),**metrics}


def summarize(rows):
    groups=defaultdict(list)
    for row in rows:groups[row['kind']].append(row)
    positives=[r for r in rows if r['relevant']]
    negatives=[r for r in rows if not r['relevant']]
    return {'at_k':{str(k):aggregate(rows,k) for k in (1,3,5,12)},
            'by_kind_at_5':{kind:aggregate(part,5) for kind,part in groups.items() if kind!='unanswerable'},
            'context_recall':statistics.mean(len(set(r['ids'])&set(r['relevant']))/len(r['relevant']) for r in positives),
            'context_precision':statistics.mean(len(set(r['ids'])&set(r['relevant']))/max(1,len(r['ids'])) for r in positives),
            'mean_context_docs':statistics.mean(len(r['ids']) for r in rows),
            'mean_prompt_chars':statistics.mean(r['prompt_chars'] for r in rows),
            'unanswerable_n':len(negatives),
            'unanswerable_nonempty_rate':statistics.mean(bool(r['ids']) for r in negatives) if negatives else None,
            'local_retrieval_ms':distribution([r['local_ms'] for r in rows]),
            'rows':rows}


async def run(args):
    import numpy as np
    # Set isolation BEFORE importing any application services. Credentials stay in RAM.
    with tempfile.TemporaryDirectory(prefix='pm-rag-eval-') as temp:
        os.environ['PM_DATA_DIR']=temp
        os.environ['PM_SKILLS_DIR']=str(Path(temp)/'skills')
        from backend.config import config
        from backend.llm.client import llm_client
        from backend.memory.schema import MemoryItem
        from backend.memory.semantic import SemanticMemory
        from backend.memory.episodic import EpisodicMemory
        from backend.memory.working import WorkingMemory
        from backend.memory.retriever import Retriever, _detect_hints, _is_aggregation
        from backend.memory.importance import score_item
        from backend.persistence.vector_store import VectorStore

        settings=json.loads(Path(args.live_settings).read_text(encoding='utf-8')) if args.live_settings else {}
        # Setting private client config readers avoids writing API keys into a temp file.
        if args.live_settings:
            llm_client._embed_cfg=lambda:dict(settings.get('embedding',{}))
            llm_client._llm_cfg=lambda:dict(settings.get('llm',{}))
        bench=dataset()
        payload=json.dumps(bench,ensure_ascii=False,sort_keys=True).encode()
        output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
        (output/'dataset.json').write_bytes(payload)
        report={'schema_version':1,'created_at':datetime.now(timezone(timedelta(hours=8))).isoformat(),
                'benchmark':bench['name'],'dataset_sha256':hashlib.sha256(payload).hexdigest(),
                'synthetic_only':True,'documents':len(bench['documents']),'queries':len(bench['queries']),
                'positive_queries':sum(bool(q['relevant']) for q in bench['queries']),
                'environment':{'python':platform.python_version(),'numpy':np.__version__},
                'scope':'Fixed-query retrieval and fixed-context QA; excludes ReAct query planning, ingestion extraction, OCR and private user data.',
                'metrics_conventions':{'binary_qrels':True,'precision_denominator':'k, including missing slots',
                    'negative_queries':'Excluded from Hit/Recall/MRR/nDCG; measured separately',
                    'context_precision':'Relevant documents / actual returned documents, macro average',
                    'latency':'Local retrieval uses cached embeddings. Network request times reported separately.'},
                'modes':{},'network':{},'generation':{'status':'not_run'},'diagnostics':{}}

        def memory(row,kind='semantic'):
            item=MemoryItem(memory_type=kind,storage_tier='long' if kind=='semantic' else 'mid',**row)
            score_item(item)
            return item
        semantic=SemanticMemory();semantic._items=[memory(d) for d in bench['documents']]
        episodic=EpisodicMemory();episodic._items=[memory(d,'episodic') for d in bench['episodes']]
        retriever=Retriever();retriever.semantic=semantic;retriever.working=WorkingMemory();retriever.episodic=episodic
        store=VectorStore()
        real_embed=llm_client.embed
        vectors={};network_ms={};network_calls=0;network_failures=0

        async def offline_embed(text):return None,0
        async def cached_embed(text):
            value=vectors.get(text)
            return (value,len(value)) if value else (None,0)
        async def fetch_vector(text):
            nonlocal network_calls,network_failures
            started=time.perf_counter();network_calls+=1
            vec,_=await real_embed(text)
            network_ms[text]=(time.perf_counter()-started)*1000
            if not vec:network_failures+=1
            else:vectors[text]=vec

        async def measure(mode, broad=False):
            rows=[]
            for case in bench['queries']:
                # One warmup, then 5 local timings. No extra network requests.
                async def retrieve():
                    if broad:return await retriever.recall(case['query'],top_k=4)
                    return {'working':[],'episodic':[],'semantic':await semantic.read(case['query'],top_k=12)}
                await retrieve();times=[]
                for _ in range(5):
                    start=time.perf_counter();result=await retrieve();times.append((time.perf_counter()-start)*1000)
                ids=[it.id for it in result['semantic']]
                messages=await retriever.build_messages(case['query'],result,broad=_is_aggregation(case['query']),hinted=_detect_hints(case['query']))
                rows.append({'query_id':case['id'],'kind':case['kind'],'query':case['query'],
                    'relevant':case['relevant'],'ids':ids,'episodic_ids':[it.id for it in result['episodic']],
                    'local_ms':statistics.median(times),'prompt_chars':sum(len(m['content']) for m in messages)})
            report['modes'][mode]=summarize(rows)
            print(f'Finished {mode}',flush=True)

        with patch('backend.memory.semantic.vector_store',store):
            llm_client.embed=offline_embed
            await measure('keyword_search_12')
            await measure('keyword_legacy_recall',True)
            e_rows=[]
            for case in bench['episode_queries']:
                items=await episodic.read(case['query'],top_k=4)
                e_rows.append({**case,'ids':[it.id for it in items]})
            report['diagnostics']['episodic_at_4']={'metrics':aggregate(e_rows,4),'rows':e_rows}

            # Independent stress fixture for the category-completion hard cap.
            original=semantic._items
            semantic._items=[memory({'id':f'h{i:02d}','category':'honor','text':f'第{i:02d}项校级荣誉奖项，内容彼此独立。'}) for i in range(60)]
            result=await retriever.recall('列出我的全部荣誉',top_k=4)
            category_messages=await retriever.build_messages('列出全部荣誉',result,broad=True,hinted=['honor'])
            report['diagnostics']['category_cap_60']={'gold':60,'returned':len(result['semantic']),
                'recall':len(result['semantic'])/60,'prompt_claims_complete':
                    any('全部档案条目' in message['content'] for message in category_messages)}
            semantic._items=original

            # Vectors use real configured model outputs, or are explicitly unavailable.
            if args.live_settings:
                unique=list(dict.fromkeys([d['text'] for d in bench['documents']]+[q['query'] for q in bench['queries']]))
                cache_path=output/'embedding-cache.json'
                cfg=settings.get('embedding',{}) or {}
                cache_key=hashlib.sha256(json.dumps({'model':cfg.get('model'),'base_url':cfg.get('base_url'),
                                                    'dataset':report['dataset_sha256']},sort_keys=True).encode()).hexdigest()
                if cache_path.exists() and not args.refresh:
                    previous=json.loads(cache_path.read_text(encoding='utf-8'))
                    if previous.get('cache_key')==cache_key:
                        vectors.update(previous.get('vectors',{}))
                pending=[text for text in unique if text not in vectors]
                # Probe once; don't flood an unavailable/unauthorized endpoint.
                if pending:
                    await fetch_vector(pending.pop(0))
                if network_failures==0:
                    semaphore=asyncio.Semaphore(3)
                    async def limited(text):
                        async with semaphore:await fetch_vector(text)
                    for i in range(0,len(pending),12):
                        await asyncio.gather(*(limited(t) for t in pending[i:i+12]))
                        cache_path.write_text(json.dumps({'cache_key':cache_key,'vectors':vectors},ensure_ascii=False),encoding='utf-8')
                        print(f'Embedding cache: {len(vectors)}/{len(unique)}',flush=True)
                complete=all(t in vectors for t in unique)
                report['network']={'embedding_model':cfg.get('model'),'embedding_calls_this_run':network_calls,
                    'embedding_failures_this_run':network_failures,'cached_texts':len(vectors),
                    'complete':complete,'request_ms':distribution(list(network_ms.values())),
                    'query_request_ms':distribution([network_ms[q['query']] for q in bench['queries'] if q['query'] in network_ms])}
                if complete:
                    active=semantic._items
                    store.vectors=np.asarray([vectors[it.text] for it in active],dtype=np.float32)
                    store.index={'ids':[it.id for it in active],'count':len(active),'dimension':store.vectors.shape[1]}
                    for i,item in enumerate(active):item.vector_id=i
                    llm_client.embed=cached_embed
                    await measure('vector_search_12')
                    await measure('vector_legacy_recall',True)
                    original_importance=[it.importance for it in active]
                    for it in active:it.importance=0
                    await measure('vector_without_importance_12')
                    for it,value in zip(active,original_importance):it.importance=value
                    # One-row dimension mismatch shows the actual keyword fallback.
                    probe=bench['queries'][0]
                    old_vectors=store.vectors;store.vectors=old_vectors[:,:-1]
                    mismatch=await semantic.read(probe['query'],top_k=12)
                    store.vectors=old_vectors
                    report['diagnostics']['dimension_mismatch_fallback']={'query':probe['query'],
                        'ids':[it.id for it in mismatch],'matches_keyword':
                        [it.id for it in mismatch]==report['modes']['keyword_search_12']['rows'][0]['ids']}
                else:report['network']['vector_evaluation_status']='unavailable_incomplete_real_embeddings'

            # Answer generation uses the production answer prompt with current tool's
            # semantic top-12 results. This is NOT an end-to-end ReAct-agent benchmark.
            if args.generation:
                if not args.live_settings:raise ValueError('--generation requires --live-settings')
                llm_client.embed=cached_embed if report['network'].get('complete') else offline_embed
                mode='vector_search_12' if report['network'].get('complete') else 'keyword_search_12'
                targets=[q for q in bench['queries'] if q['generation']][:args.generation]
                gen_rows=[]
                for case in targets:
                    recalled=await semantic.read(case['query'],top_k=12)
                    messages=await retriever.build_messages(case['query'],{'semantic':recalled,'working':[],'episodic':[]})
                    started=time.perf_counter()
                    try:
                        answer=await llm_client.chat(messages,temperature=0.4,max_tokens=1024)
                        fact_hits=[bool(f.lower() in answer.lower()) for f in case['facts']]
                        gen_rows.append({'query_id':case['id'],'query':case['query'],'relevant':case['relevant'],
                            'facts':case['facts'],'fact_hits':fact_hits,'answer':answer,
                            'retrieved_ids':[it.id for it in recalled],'error':None,
                            'generation_ms':(time.perf_counter()-started)*1000})
                    except Exception as exc:
                        gen_rows.append({'query_id':case['id'],'query':case['query'],'facts':case['facts'],
                                         'relevant':case['relevant'],'error':type(exc).__name__})
                    (output/'generation-progress.json').write_text(json.dumps(gen_rows,ensure_ascii=False,indent=2),encoding='utf-8')
                    print(f'Generation {len(gen_rows)}/{len(targets)}',flush=True)
                success=[r for r in gen_rows if not r['error']]
                factual=[r for r in success if r['facts']]
                report['generation']={'status':'completed','retrieval_mode':mode,'model':settings.get('llm',{}).get('model'),
                    'attempted':len(gen_rows),'success':len(success),'rows':gen_rows,
                    'fact_anchor_recall':statistics.mean(sum(r['fact_hits'])/len(r['facts']) for r in factual) if factual else None,
                    'all_fact_anchors_present_rate':statistics.mean(all(r['fact_hits']) for r in factual) if factual else None,
                    'positive_n':len(factual),'latency_ms':distribution([r['generation_ms'] for r in success]),
                    'faithfulness':'not_automatically_scored; fact string presence is not entailment or absence of hallucinations'}

        # Capture source provenance without dumping config, credentials or private paths.
        report['source_sha256']={name:hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in (
            'backend/memory/semantic.py','backend/memory/retriever.py','backend/memory/episodic.py',
            'backend/persistence/vector_store.py','backend/evaluation/fixtures.py','backend/evaluation/rag.py')}
        (output/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'output':str(output),'modes':list(report['modes']),
                          'network':report['network'],'generation_status':report['generation']['status']},ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default='build/rag-evaluation')
    parser.add_argument('--live-settings',help='Read model credentials from this settings.json into RAM; synthetic material only')
    parser.add_argument('--generation',type=int,default=0,choices=range(0,21),metavar='0..20',help='Actual billed answer calls, default 0')
    parser.add_argument('--refresh',action='store_true',help='Ignore cached synthetic embeddings')
    args=parser.parse_args()
    asyncio.run(run(args))


if __name__=='__main__':main()

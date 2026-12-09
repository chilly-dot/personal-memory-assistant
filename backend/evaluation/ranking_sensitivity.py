"""Quantify provider batch/single numerical drift without relaxing failed tolerances."""
from __future__ import annotations
import argparse
import asyncio
import json
import os
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

from .ranking_benchmark import cache_db, digest, live_embedding_settings, public_embedding, save, source_hashes
from .ranking_dataset import corpus
from .ranking_metrics import score


def sample_queries(bench):
    result=[]
    for kind in ('exact','paraphrase','colloquial','typo','long','multi_condition','aggregate','temporal','unanswerable'):
        part=[q for q in bench['queries'] if q['memory']=='semantic' and q['kind']==kind]
        n=16 if kind=='unanswerable' else 10
        result += [part[int(i*len(part)/n)] for i in range(n)]
    return result


async def fetch(out):
    import numpy as np
    from backend.llm.client import llm_client
    from backend.llm.transport import post_model_json
    bench=json.loads((out/'dataset.json').read_text(encoding='utf-8'));cfg=live_embedding_settings()
    frozen=json.loads((out/'frozen.json').read_text(encoding='utf-8'))
    if public_embedding(cfg)!=frozen['embedding']:raise ValueError('Embedding provider differs')
    db=cache_db(out,frozen['embedding'])
    keys=[q['id'] for q in sample_queries(bench)]
    selected=[d['text'] for d in bench['semantic_core']]+[q['query'] for q in sample_queries(bench)]
    selected=list(dict.fromkeys(selected))
    target=out/'single-input-vectors.npz';index_path=out/'single-input-index.json'
    existing=json.loads(index_path.read_text(encoding='utf-8')) if index_path.exists() else []
    values=dict(zip(existing,np.load(target)['vectors'])) if target.exists() else {}
    sem=asyncio.Semaphore(4);times=[]
    async def one(text):
        if digest(text.encode()) in values:return
        async with sem:
            start=time.perf_counter();vector,dimension=await llm_client.embed(text)
            if vector is None or dimension!=2560:raise ValueError('Single-input embedding failed; no fallback accepted')
            values[digest(text.encode())]=np.asarray(vector,dtype=np.float32)
            times.append((time.perf_counter()-start)*1000)
            if len(times)%25==0:print(f'Single-input validation {len(times)}/{len(selected)}',flush=True)
    with patch.object(llm_client,'_embed_cfg',return_value=cfg):
        await asyncio.gather(*(one(text) for text in selected))
        # Repeat the same single-input and same batch request to distinguish numerical
        # service variability from an exclusively batch-format effect.
        pair=[bench['semantic_core'][0]['text'],sample_queries(bench)[0]['query']]
        repeats=[]
        for text in pair:
            vector,_=await llm_client.embed(text);a=values[digest(text.encode())];b=np.asarray(vector,dtype=np.float32)
            repeats.append({'format':'single_repeat','cosine':float(a@b/(np.linalg.norm(a)*np.linalg.norm(b))),
                            'max_abs_delta':float(np.abs(a-b).max())})
        batches=[]
        for _ in range(2):
            response=await post_model_json(cfg['base_url'].rstrip('/')+'/embeddings',
                headers={'authorization':'Bearer '+cfg['api_key'],'content-type':'application/json'},
                json={'model':cfg['model'],'input':pair},timeout=60)
            if response.status_code!=200:raise ValueError(f'Repeat batch HTTP {response.status_code}')
            batches.append([np.asarray(r['embedding'],dtype=np.float32) for r in sorted(response.json()['data'],key=lambda r:r['index'])])
        for a,b in zip(*batches):
            repeats.append({'format':'batch_repeat','cosine':float(a@b/(np.linalg.norm(a)*np.linalg.norm(b))),
                            'max_abs_delta':float(np.abs(a-b).max())})
    save(index_path,list(values));np.savez_compressed(target,vectors=np.stack(list(values.values())))
    drift=[]
    for text in selected:
        baseline=db.execute('SELECT vector FROM vectors WHERE text_sha=?',(digest(text.encode()),)).fetchone()
        a=np.frombuffer(baseline[0],dtype=np.float32);b=values[digest(text.encode())]
        drift.append({'text_sha256':digest(text.encode()),'cosine':float(a@b/(np.linalg.norm(a)*np.linalg.norm(b))),
                      'max_abs_delta':float(np.abs(a-b).max())})
    db.close()
    save(out/'single-input-drift.json',{'sample_queries':keys,'single_texts':len(selected),'comparisons':drift,
        'repeats':repeats,'single_request_ms':times,
        'note':'100 core documents +96 stratified queries; noise vectors remain batch encoded. This is not a full 10000-document single-input rebuild.'})
    print(json.dumps({'sample_queries':len(keys),'single_texts':len(selected),'min_batch_single_cosine':min(r['cosine'] for r in drift),
                      'repeat_comparisons':repeats}),flush=True)


async def run(out):
    import numpy as np
    from backend.llm.client import llm_client
    from backend.memory.schema import MemoryItem
    from backend.memory.semantic import SemanticMemory
    from backend.memory.importance import score_item
    from backend.persistence.vector_store import VectorStore
    import backend.memory.semantic as module
    bench=json.loads((out/'dataset.json').read_text(encoding='utf-8'))
    frozen=json.loads((out/'frozen.json').read_text(encoding='utf-8'))
    if source_hashes()!=frozen['source_sha256']:raise ValueError('Production source changed')
    db=cache_db(out,frozen['embedding'])
    original={key:np.frombuffer(blob,dtype=np.float32).copy() for key,blob in db.execute('SELECT text_sha,vector FROM vectors')};db.close()
    singles=dict(zip(json.loads((out/'single-input-index.json').read_text(encoding='utf-8')),np.load(out/'single-input-vectors.npz')['vectors']))
    queries=sample_queries(bench);rows=[];groups=defaultdict(list)
    for noise in ('low','high'):
        for size in (100,1000,5000,10000):
            docs=corpus(bench,'semantic',size,noise)
            items=[MemoryItem(memory_type='semantic',storage_tier='long',**row) for row in docs]
            for i,item in enumerate(items):score_item(item);item.vector_id=i
            memory=SemanticMemory();memory._items=items
            matrix=np.stack([original[digest(item.text.encode())] for item in items])
            baseline={}
            for mode in ('batch','single_query','single_core_and_query'):
                store=VectorStore();store.vectors=matrix.copy()
                if mode=='single_core_and_query':
                    for i,item in enumerate(items):
                        if item.metadata.get('noise') is None:store.vectors[i]=singles[digest(item.text.encode())]
                store.index={'count':size,'dimension':2560,'ids':[item.id for item in items],'model':frozen['embedding']['model']}
                async def embedding(text):
                    vector=(original if mode=='batch' else singles)[digest(text.encode())]
                    return vector.tolist(),len(vector)
                with patch.object(llm_client,'embed',side_effect=embedding),patch.object(module,'vector_store',store):
                    for q in queries:
                        for k in (1,5,20):
                            ids=[item.id for item in await memory.read(q['query'],top_k=k)]
                            metrics=score(ids,q['grades'],k)
                            if mode=='batch':baseline[(q['id'],k)]={'ids':ids,'metrics':metrics};continue
                            base=baseline[(q['id'],k)]
                            row={'noise':noise,'size':size,'mode':mode,'query_id':q['id'],'kind':q['kind'],'k':k,
                                 'ids':ids,'baseline_ids':base['ids'],'exact_order_agreement':float(ids==base['ids']),
                                 'set_overlap':len(set(ids)&set(base['ids']))/k,
                                 'metrics':metrics,'baseline_metrics':base['metrics']}
                            rows.append(row);groups[(noise,size,mode,k)].append(row)
            print(f'Sensitivity complete: {noise}/{size}',flush=True)
    summary=[]
    for key,part in groups.items():
        positive=[r for r in part if r['metrics']]
        summary.append({'noise':key[0],'size':key[1],'mode':key[2],'k':key[3],'queries':len(part),'positive_queries':len(positive),
             'exact_order_agreement':sum(r['exact_order_agreement'] for r in part)/len(part),
             'mean_set_overlap':sum(r['set_overlap'] for r in part)/len(part),
             'mean_metric_deltas':{f:sum(r['metrics'][f]-r['baseline_metrics'][f] for r in positive)/len(positive)
                  for f in ('precision','recall','hit','mrr_at_k','ndcg')}})
    save(out/'embedding-sensitivity.json',{'summary':summary,'rows':rows,'source_unchanged':source_hashes()==frozen['source_sha256'],
          'scope':'96 fixed queries, all8 scale/noise cells, production K1/5/20; compare batch baseline vs single-query and single-core+query; noise embeddings are not rebuilt singly.'})
    print('Embedding sensitivity complete.',flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('fetch','run'))
    p.add_argument('--source',default='build/rag-ranking-evaluation-v2-complete');args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='pm-ranking-sensitivity-') as isolated:
        os.environ['PM_DATA_DIR']=isolated;os.environ['PM_SKILLS_DIR']=str(Path(isolated)/'skills')
        asyncio.run((fetch if args.action=='fetch' else run)(Path(args.source)))


if __name__=='__main__':main()

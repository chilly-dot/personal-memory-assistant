"""Single-vs-batch provider check and machine metadata, isolated from real app data."""
from __future__ import annotations
import argparse
import asyncio
import json
import os
import platform
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from .ranking_benchmark import cache_db, digest, live_embedding_settings, public_embedding, save


async def check(out):
    import numpy as np
    bench=json.loads((out/'dataset.json').read_text(encoding='utf-8'))
    frozen=json.loads((out/'frozen.json').read_text(encoding='utf-8'))
    cfg=live_embedding_settings()
    if public_embedding(cfg)!=frozen['embedding']:raise ValueError('Configured provider changed')
    db=cache_db(out,frozen['embedding'])
    from backend.llm.client import llm_client
    docs=bench['semantic_core'];queries=[q for q in bench['queries'] if q['memory']=='semantic']
    selections=[('first_document',docs[0]['text']),('long_document',max(docs,key=lambda r:len(r['text']))['text']),
                ('current_preference',next(d['text'] for d in docs if d['id']=='sp0new')),
                ('exact_query',queries[0]['query']),('typo_query',next(q['query'] for q in queries if q['kind']=='typo')),
                ('aggregate_query',next(q['query'] for q in queries if q['kind']=='aggregate'))]
    rows=[]
    with patch.object(llm_client,'_embed_cfg',return_value=cfg):
        for name,text in selections:
            old=db.execute('SELECT vector FROM vectors WHERE text_sha=?',(digest(text.encode()),)).fetchone()
            if not old:raise ValueError('Missing cached reference')
            cached=np.frombuffer(old[0],dtype=np.float32)
            start=time.perf_counter();result,dimension=await llm_client.embed(text)
            if result is None:raise ValueError('Single production embed failed; no fallback accepted')
            vector=np.asarray(result,dtype=np.float32)
            cosine=float(cached@vector/(np.linalg.norm(cached)*np.linalg.norm(vector)))
            delta=float(np.abs(cached-vector).max())
            rows.append({'sample':name,'dimension':dimension,'cosine':cosine,'max_abs_delta':delta,
                         'elapsed_ms':(time.perf_counter()-start)*1000,'passed':cosine>.99999 and delta<1e-4})
    db.close()
    result={'purpose':'Six real production single-input calls compared with cached batch inputs; no random vectors or keyword fallbacks.',
            'samples':rows,'all_passed':all(row['passed'] for row in rows),
            'environment':{'numpy':np.__version__,'python':platform.python_version(),'logical_cpus':os.cpu_count()}}
    save(out/'single-batch-validation.json',result)
    print(json.dumps(result,ensure_ascii=False))
    if not result['all_passed']:raise ValueError('Batch and single embeddings differ materially')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',default='build/rag-ranking-evaluation-v2-complete')
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='pm-ranking-validation-') as isolated:
        os.environ['PM_DATA_DIR']=isolated;os.environ['PM_SKILLS_DIR']=str(Path(isolated)/'skills')
        asyncio.run(check(Path(args.source)))


if __name__=='__main__':main()

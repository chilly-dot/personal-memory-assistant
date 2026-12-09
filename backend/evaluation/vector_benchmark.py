"""Interleaved old/new search benchmark, same matrix, queries and process."""
import argparse
import ast
import hashlib
import json
import os
import subprocess
import tempfile
import time
import tracemalloc
from pathlib import Path


def run(args):
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='pm-vector-benchmark-') as temp:
        os.environ['PM_DATA_DIR']=temp
        import numpy as np
        from backend.persistence.vector_store import VectorStore
        from .rag import distribution
        revision=subprocess.check_output(['git','rev-parse','--verify',args.baseline_ref+'^{commit}']).decode().strip()
        source=subprocess.check_output(['git','show',revision+':backend/persistence/vector_store.py']).decode('utf-8')
        tree=ast.parse(source);cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='VectorStore')
        original=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='search')
        namespace={'np':np};exec(compile(ast.Module(body=[original],type_ignores=[]),'<baseline-vector-search>','exec'),namespace)
        before=namespace['search'];rng=np.random.default_rng(20261025)
        report={'baseline_source':revision+':backend/persistence/vector_store.py',
            'baseline_source_sha256':hashlib.sha256(source.encode()).hexdigest(),
            'after_source_sha256':hashlib.sha256(Path('backend/persistence/vector_store.py').read_bytes()).hexdigest(),
            'method':'Same immutable float32 matrix and 40 queries; old/new order alternates; warm search; tracemalloc peak separately measured',
            'dimensions':2560,'rows':[]}
        for size in (100,1000,10000):
            store=VectorStore();store.vectors=rng.normal(size=(size,2560)).astype(np.float32);store.index={'ids':[str(i) for i in range(size)]}
            queries=[rng.normal(size=2560).astype(np.float32).tolist() for _ in range(40)]
            before(store,queries[0],12);store.search(queries[0],12)
            timings={'before':[],'after':[]};exact=0;max_error=0
            for i,q in enumerate(queries):
                found={}
                order=['before','after'] if i%2==0 else ['after','before']
                for phase in order:
                    start=time.perf_counter()
                    found[phase]=before(store,q,12) if phase=='before' else store.search(q,12)
                    timings[phase].append((time.perf_counter()-start)*1000)
                exact+=([x[2] for x in found['before']]==[x[2] for x in found['after']])
                max_error=max(max_error,max(abs(a[1]-b[1]) for a,b in zip(found['before'],found['after'])))
            peak={}
            for phase in ('before','after'):
                tracemalloc.start()
                before(store,queries[0],12) if phase=='before' else store.search(queries[0],12)
                _,peak[phase]=tracemalloc.get_traced_memory();tracemalloc.stop()
            row={'size':size,'before_ms':distribution(timings['before']),'after_ms':distribution(timings['after']),
                'identical_top12_queries':exact,'queries':40,'max_score_delta':max_error,'peak_temporary_bytes':peak}
            report['rows'].append(row)
        (out/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report['rows'][-1]))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True)
    p.add_argument('--baseline-ref',default='HEAD',help='Revision containing the original implementation; preserve the recorded hash for future reruns')
    run(p.parse_args())

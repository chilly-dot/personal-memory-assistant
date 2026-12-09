"""Offline actual-model ranking replay across order, IDs, caches and CPU threads.

Checks full top-eight logical source order, independently from answer relevance.
Frozen replay fingerprints must also match on CI; rounded scores are diagnostic,
not a substitute for checking which documents actually reach the user.
"""
import argparse
from collections import OrderedDict
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import random
import sys
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
BASELINE=ROOT/'qa/team-rank-stability-baseline.json'


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def evaluate(output,check):
    def offline(event,args):
        if event in ('socket.connect','socket.sendto'):raise RuntimeError('Offline ranking replay blocks network')
    sys.addaudithook(offline)
    import onnxruntime as ort
    from backend import team_semantic as semantic
    from backend.evaluation.team_cross_language import dataset as original
    from backend.evaluation.team_language_challenge import dataset as challenge
    if not semantic.available():raise RuntimeError('Verified local model and optional runtime are required')
    sources={p:hashlib.sha256((ROOT/p).read_bytes().replace(b'\r\n',b'\n')).hexdigest() for p in (
        'backend/team_semantic.py','backend/team_semantic_model.py','backend/evaluation/team_cross_language.py',
        'backend/evaluation/team_language_challenge.py','scripts/evaluate_team_rank_stability.py')}
    scenarios=('cold-original','cold-reverse','cold-shuffle','partial-cache','evicted-cache','restart-one-thread')
    trials=[];fingerprints={};failures=[]
    model=None
    for scenario in scenarios:
        # A fresh session also tests restart behavior, not just a process-wide cache.
        model=semantic.Encoder(semantic.model_dir())
        if scenario=='restart-one-thread':
            opts=ort.SessionOptions();opts.intra_op_num_threads=1;opts.inter_op_num_threads=1
            opts.use_deterministic_compute=True
            opts.graph_optimization_level=ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
            model.session=ort.InferenceSession(str(semantic.model_dir()/semantic.INFERENCE_FILE),sess_options=opts,providers=['CPUExecutionProvider'])
        for label,fixture in (('original',original),('challenge',challenge)):
            documents,cases,_=fixture();dataset_hash=digest((documents,cases))
            rng=random.Random('rank-replay-'+scenario+'-'+label)
            mapping={d['id']:hashlib.sha256(str(rng.getrandbits(128)).encode()).hexdigest()[:16] for d in documents}
            reverse={value:key for key,value in mapping.items()}
            docs=[dict(d,id=mapping[d['id']],space=label,version=1) for d in documents]
            if scenario=='cold-reverse':docs.reverse()
            elif scenario!='cold-original':rng.shuffle(docs)
            model.cache=OrderedDict();model.cache_bytes=0
            if scenario=='partial-cache':list(model.documents(docs[::3]))
            if scenario=='evicted-cache':
                with patch.object(semantic,'CACHE_BYTES',128*1024):list(model.documents(docs))
            initial_cached=len(model.cache);started=time.perf_counter();rows=[]
            with patch.object(semantic,'encoder',return_value=model):
                for case in cases:
                    diagnostics={};found=semantic.search(docs,case['query'],8,diagnostics)
                    ids=[reverse[r['id']] for r in found]
                    rows.append({'id':case['id'],'retrieved':ids,'scores':[r['semantic_score'] for r in found],
                                 'spans':[r['span'] for r in found],
                                 'hit_at_1':bool(ids and ids[0] in case['grades']),
                                 'recall_at_8':sum(i in ids for i in case['grades'])/len(case['grades'])})
            rankings={r['id']:r['retrieved'] for r in rows}
            signature=digest(rankings)
            if label not in fingerprints:fingerprints[label]=signature
            if fingerprints[label]!=signature:failures.append(label+': '+scenario+' changes top-eight ranking')
            trials.append({'scenario':scenario,'dataset':label,'dataset_sha256':dataset_hash,'documents':len(docs),
                           'initial_cached_documents':initial_cached,'rank_sha256':signature,
                           'hit_at_1':sum(r['hit_at_1'] for r in rows)/len(rows),
                           'recall_at_8':sum(r['recall_at_8'] for r in rows)/len(rows),
                           'seconds':time.perf_counter()-started,'rows':rows})
            print(json.dumps({k:v for k,v in trials[-1].items() if k!='rows'}),flush=True)
        del model
    baseline=json.loads(BASELINE.read_text(encoding='utf-8')) if BASELINE.exists() else None
    if check:
        if baseline is None:failures.append('Missing frozen ranking baseline')
        elif baseline['policy']!=semantic.POLICY:failures.append('Unexpected encoding policy')
        else:
            for label in fingerprints:
                if fingerprints[label]!=baseline['rank_sha256'][label]:failures.append(label+': frozen cross-environment ranking mismatch')
                expected=baseline['dataset_sha256'][label]
                if any(t['dataset_sha256']!=expected for t in trials if t['dataset']==label):failures.append(label+': dataset changed')
    report={'policy':semantic.POLICY,'encoding_profile':semantic.ENCODING_PROFILE,
            'source_sha256':sources,'model_sha256':semantic.FILES[semantic.INFERENCE_FILE][1],
            'source_model_sha256':semantic.FILES['model.onnx'][1],
            'runtime':{'python':platform.python_version(),'platform':sys.platform,'machine':platform.machine(),
                       'processor':platform.processor(),'onnxruntime':importlib.metadata.version('onnxruntime'),
                       'tokenizers':importlib.metadata.version('tokenizers'),'numpy':importlib.metadata.version('numpy'),
                       'ort_build':ort.get_build_info()},
            'rank_sha256':fingerprints,'trials':trials,'offline_network_blocked':True,'paid_model_calls':False,
            'acceptance':{'passed':not failures,'frozen_cross_environment_check':check,'failures':failures},
            'limits':['Synthetic development regression, not blinded relevance validation.',
                      'Ranking equality is checked for top eight, not byte-identical vectors or all CPU architectures.',
                      'Relevance quality is evaluated separately; stable wrong answers remain wrong.']}
    if any(hashlib.sha256((ROOT/p).read_bytes().replace(b'\r\n',b'\n')).hexdigest()!=value for p,value in sources.items()):
        raise RuntimeError('Sources changed during replay; rerun')
    output.mkdir(parents=True,exist_ok=True)
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if failures:raise RuntimeError('Ranking replay failed: '+str(failures))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'build/team-rank-stability/replay')
    parser.add_argument('--check',action='store_true');args=parser.parse_args()
    output=args.output.resolve()
    if not output.is_relative_to(ROOT/'build'):parser.error('Output must be inside build/')
    evaluate(output,args.check)

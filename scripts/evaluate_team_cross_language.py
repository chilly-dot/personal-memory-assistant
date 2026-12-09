"""Real local CPU embeddings on separate synthetic bilingual topics, offline."""
import argparse
from contextlib import contextmanager
import json
import hashlib
import importlib.metadata
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def worker(args):
    def offline(event,values):
        if event in ('socket.connect','socket.sendto'):raise RuntimeError('Offline evaluation blocks network')
    sys.addaudithook(offline)
    from backend import accounts,collaboration as teams,team_semantic as semantic
    from backend.runtime_paths import account_scope,ROOT_DATA_DIR
    from backend.evaluation.team_cross_language import dataset
    if args.challenge:
        from backend.evaluation.team_language_challenge import dataset
    from backend.evaluation.team_passage_v3 import search as previous
    from backend.evaluation.ranking_metrics import score
    from backend.evaluation.team_evidence import verify_result
    from unittest.mock import patch
    if not ROOT_DATA_DIR.resolve().is_relative_to(ROOT/'build'):raise RuntimeError('Disposable data directory required')
    if not semantic.available():raise RuntimeError('Install the verified local model and optional runtime first')
    docs,cases,probes=dataset();account=accounts.register('Synthetic bilingual evaluator','synthetic-only-password')
    traces=[];timings=[];cold=None;mapping={};reverse={};sources={}
    with account_scope(account['id']):
        space=teams.create_org('Synthetic independent bilingual')['space_id']
        for start in range(0,len(docs),100):
            with teams.transaction() as db:
                @contextmanager
                def fixture_transaction():yield db
                with patch.object(teams,'transaction',fixture_transaction):
                    for doc in docs[start:start+100]:
                        saved=teams.save_document(space,doc['title'],doc['body'])
                        mapping[doc['id']]=saved['id'];reverse[saved['id']]=doc['id'];sources[saved['id']]=doc
        for i,case in enumerate(cases):
            # Record the first full request including model/index cold work.
            if cold is None:
                t=time.perf_counter();teams.search(space,case['query'],8);cold=(time.perf_counter()-t)*1000
            for name,search in [('passage_v3',previous),('current',teams.search)]:
                detail={};t=time.perf_counter();production=search(space,case['query'],8,diagnostics=detail)
                ms=(time.perf_counter()-t)*1000
                found=search(space,case['query'],20)
                if [r['id'] for r in production]!=[r['id'] for r in found[:8]]:raise RuntimeError('K prefix mismatch')
                for item in found:verify_result(item,sources[item['id']])
                ids=[reverse[r['id']] for r in found]
                traces.append({'id':case['id'],'strategy':name,'query':case['query'],'retrieved':ids,
                    'metrics':{str(k):score(ids,case['grades'],k) for k in (1,3,5,8,10,20)},
                    'evidence_recall_at_8':float(any(reverse[r['id']] in case['grades'] and case['fact'] in r['text'] for r in production)),
                    'duration_ms':ms,'diagnostics':detail})
            print('bilingual question '+str(i+1)+'/'+str(len(cases)),flush=True)
        probe_results=[]
        for query in probes:
            found=teams.search(space,query,8)
            probe_results.append({'query':query,'returned':len(found),'scope':'No gold answer exists; retrieval nonempty is not an answer-faithfulness test'})
        for query in ('VOID-9901 权限审批','MISSING-9902 vacation request'):
            if teams.search(space,query,8):raise RuntimeError('Explicit unknown identifier returned evidence')
    summary=[]
    for name in ('passage_v3','current'):
        rows=[r for r in traces if r['strategy']==name]
        for k in (1,3,5,8,10,20):
            summary.append({'strategy':name,'k':k,'questions':len(rows),'metrics':{key:statistics.fmean(r['metrics'][str(k)][key] for r in rows)
                for key in ('precision','recall','hit','mrr_at_k','ndcg')},
                'evidence_recall_at_8':statistics.fmean(r['evidence_recall_at_8'] for r in rows),
                'p50_ms':statistics.median(r['duration_ms'] for r in rows),
                'p95_ms':sorted(r['duration_ms'] for r in rows)[int(len(rows)*.95)]})
    one=next(s for s in summary if s['strategy']=='current' and s['k']==1)
    eight=next(s for s in summary if s['strategy']=='current' and s['k']==8)
    baseline=(json.loads((ROOT/'qa/team-language-challenge-baseline.json').read_text())
              if args.challenge else json.loads((ROOT/'qa/team-cross-language-baseline.json').read_text()))
    failures=[]
    for ok,label in [(len(cases)==baseline['positive_questions'],'question count'),
        (baseline['minimum_hit_at_1'] is None or one['metrics']['hit']>=baseline['minimum_hit_at_1'],'Hit@1'),
        (eight['metrics']['recall']>=baseline['minimum_recall_at_8'],'Recall@8'),
        (eight['evidence_recall_at_8']>=baseline['minimum_evidence_recall_at_8'],'Evidence Recall@8')]:
        if not ok:failures.append(label)
    report={'profile':'challenge-development-regression' if args.challenge else 'frozen-original','model':semantic.MODEL_ID,'revision':semantic.REVISION,'model_sha256':semantic.FILES[semantic.INFERENCE_FILE][1],
        'source_model_sha256':semantic.FILES['model.onnx'][1],
        'source_sha256':{f:hashlib.sha256((ROOT/f).read_bytes().replace(b'\r\n',b'\n')).hexdigest() for f in ('backend/collaboration.py','backend/team_retrieval.py','backend/team_semantic.py','backend/evaluation/team_cross_language.py','backend/evaluation/team_language_challenge.py','scripts/evaluate_team_cross_language.py','qa/team-cross-language-baseline.json','qa/team-language-challenge-baseline.json')},
        'runtime':{'onnxruntime':importlib.metadata.version('onnxruntime'),'tokenizers':importlib.metadata.version('tokenizers'),
                   'encoding_profile':semantic.ENCODING_PROFILE,'semantic_policy':semantic.POLICY},
        'dataset_sha256':hashlib.sha256(json.dumps((docs,cases),ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
        'documents':len(docs),'questions':len(cases),'summary':summary,'traces':traces,
        'first_request_cold_ms':cold,'generic_no_answer_probes':probe_results,
        'paid_model_calls':False,'offline_network_blocked':True,'actual_local_model':True,
        'limits':['Synthetic topics, not blinded natural-user validation.','Cosine similarity is not answer confidence; no generated answers were evaluated.',
                  'First request cold work is reported separately; other latency samples include per-query work and cache behavior.'],
        'acceptance':{'passed':not failures,'quality_threshold_enforced':True,
                      'scope':'Development regression thresholds; not blind' if args.challenge else 'Frozen quality thresholds',
                      'failures':failures,'baseline':baseline}}
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'acceptance':report['acceptance'],'current_at_1':one,'current_at_8':eight,'first_cold_ms':cold}))
    if args.check and failures:raise RuntimeError('Independent bilingual evaluation failed: '+str(failures))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,default=Path('build/team-cross-language'))
    parser.add_argument('--worker',action='store_true');parser.add_argument('--check',action='store_true')
    parser.add_argument('--challenge',action='store_true',help='Separate development regression set for confusable/mixed-language queries');args=parser.parse_args()
    args.output=args.output.resolve()
    if not args.output.is_relative_to(ROOT/'build'):parser.error('Output must be inside build/')
    if args.worker:return worker(args)
    with tempfile.TemporaryDirectory(prefix='bilingual-',dir=ROOT/'build') as home:
        env={**os.environ,'PM_DATA_DIR':str(Path(home)/'data'),'PM_APP_HOME':home,'PM_SKILLS_DIR':str(Path(home)/'skills'),'PM_TEAM_SEMANTIC':'auto'}
        command=[sys.executable,str(Path(__file__).resolve()),'--worker','--output',str(args.output)]
        if args.check:command.append('--check')
        if args.challenge:command.append('--challenge')
        subprocess.run(command,cwd=ROOT,env=env,check=True,timeout=1200)


if __name__=='__main__':main()

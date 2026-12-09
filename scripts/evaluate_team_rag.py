"""Compare actual authorized team retrieval, using synthetic data and no model calls."""
import argparse
import csv
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime,timezone
import hashlib
import importlib.metadata
import json
import math
import os
import platform
from pathlib import Path
import statistics
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from uuid import UUID

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def percentile(values,p):
    values=sorted(values)
    return values[max(0,math.ceil(len(values)*p)-1)] if values else None


def summarize(rows):
    groups=defaultdict(list)
    for row in rows:
        gold_count=row['metrics']['gold_count'] if row['metrics'] else 0
        for dimension,value in (('overall','all'),('kind',row['kind']),('partition',row['partition']),('gold_count',str(gold_count))):
            groups[(row['strategy'],row['scale'],row['noise'],row['k'],dimension,value)].append(row)
    result=[]
    for key,part in sorted(groups.items()):
        positive=[r for r in part if r['metrics'] is not None];negative=[r for r in part if r['metrics'] is None]
        metrics={f:statistics.fmean(r['metrics'][f] for r in positive) if positive else None
                 for f in ('precision','recall','hit','mrr_at_k','ndcg','precision_ceiling_attainment')}
        metrics.update(evidence_recall=statistics.fmean(r['evidence_recall'] for r in positive) if positive else None,
                       context_answerability=statistics.fmean(r['context_answerability'] for r in positive) if positive else None,
                       unanswerable_nonempty_rate=statistics.fmean(bool(r['retrieved']) for r in negative) if negative else None)
        available=[r['candidate_recall'] for r in positive if r.get('candidate_recall') is not None]
        metrics['candidate_recall']=statistics.fmean(available) if available else None
        repeated=[r['repeat_k8_ms'] for r in part if r.get('repeat_k8_ms') is not None]
        result.append(dict(zip(('strategy','scale','noise','k','dimension','value'),key))|
                      {'questions':len(part),'positive':len(positive),'negative':len(negative),'metrics':metrics,
                       'p50_ms':percentile([r['duration_ms'] for r in part],.5),'p95_ms':percentile([r['duration_ms'] for r in part],.95),
                       'p50_k8_ms':percentile([r['k8_duration_ms'] for r in part],.5),
                       'p95_k8_ms':percentile([r['k8_duration_ms'] for r in part],.95),
                       'p95_repeat_k8_ms':percentile(repeated,.95),
                       'mean_payload_chars':statistics.fmean(r['payload_chars'] for r in part)})
    return result


def acceptance(report, baseline):
    """Frozen data, scale coverage and absolute/relative quality checks."""
    failures=[];historical_tradeoffs=[]
    for field in ('dataset_sha256','legacy_sha256'):
        if report.get(field)!=baseline[field]:failures.append(field+' changed')
    if report.get('local_semantic',{}).get('enabled') and 'minimum_semantic_recall_at_8' in baseline:
        for scale in baseline['required_scales']:
            for noise in baseline['required_noise']:
                value=next((s['metrics']['recall'] for s in report['summary'] if s['strategy']=='current' and
                    s['scale']==scale and s['noise']==noise and s['k']==8 and s['dimension']=='kind' and s['value']=='semantic_gap'),None)
                if value is None or value<baseline['minimum_semantic_recall_at_8']:
                    failures.append(f'{scale}/{noise}/semantic_gap below required recall')
    if 'previous_sha256' in baseline and report.get('previous_sha256')!=baseline['previous_sha256']:
        failures.append('previous_sha256 changed')
    for scale in baseline['required_scales']:
        for noise in baseline['required_noise']:
            part=[s for s in report['summary'] if s['scale']==scale and s['noise']==noise and
                  s['k']==baseline['k'] and s['dimension']=='overall']
            current=next((s for s in part if s['strategy']=='current'),None)
            comparisons=baseline.get('comparisons',['round5'])
            previous=[next((s for s in part if s['strategy']==name),None) for name in comparisons]
            label=f'{scale}/{noise}'
            if not current or any(s is None for s in previous):failures.append(label+' missing comparison');continue
            for summary in (current,*previous):
                for field,expected in baseline['expected_counts'].items():
                    if summary.get(field)!=expected:failures.append(label+'/'+field+' incomplete question set')
            for field,minimum in baseline['minimum'].items():
                value=current['metrics'].get(field)
                if value is None or value<minimum:failures.append(label+'/'+field+' below frozen minimum')
                for old in previous:
                    old_value=old['metrics'].get(field)
                    if value is not None and old_value is not None and value+baseline['regression_tolerance']<old_value:
                        failures.append(label+'/'+field+' regressed against '+old['strategy'])
            rate=current['metrics'].get('unanswerable_nonempty_rate')
            if rate is None or rate>baseline['max_unanswerable_nonempty_rate']:failures.append(label+' no-answer regression')
    # Also guard each reported subgroup at every K, so aggregate gains cannot
    # hide a material loss on e.g. long multi-passage or contact questions.
    for scale in baseline['required_scales']:
        for noise in baseline['required_noise']:
            reference=[s for s in report['summary'] if s['strategy']=='current' and s['scale']==scale and
                       s['noise']==noise and s['k']==baseline['k']]
            for ref in reference:
                for k in baseline.get('regression_ks',[]):
                    matching=[s for s in report['summary'] if s['scale']==scale and s['noise']==noise and s['k']==k and
                              s['dimension']==ref['dimension'] and s.get('value')==ref.get('value')]
                    current=next((s for s in matching if s['strategy']=='current'),None)
                    label=f"{scale}/{noise}/{k}/{ref['dimension']}/{ref.get('value')}"
                    for strategy in baseline.get('comparisons',['round5']):
                        old=next((s for s in matching if s['strategy']==strategy),None)
                        if current is None or old is None:
                            failures.append(label+' missing subgroup comparison');continue
                        for field in ('precision','recall','hit','mrr_at_k','ndcg'):
                            value=current['metrics'].get(field);previous=old['metrics'].get(field)
                            if value is not None and previous is not None and value+baseline['regression_tolerance']<previous:
                                if strategy in baseline.get('subgroup_comparisons',baseline.get('comparisons',['round5'])):
                                    failures.append(label+'/'+field+' regressed against '+strategy)
                                else:
                                    historical_tradeoffs.append({'group':label,'metric':field,'baseline':strategy,'previous':previous,'current':value})
    return {'passed':not failures,'failures':failures,'historical_tradeoffs':historical_tradeoffs,'baseline_version':baseline['version']}


def write_report(report,out):
    from backend.evaluation.team_report import dashboard
    (out/'report.json').write_text(json.dumps({k:v for k,v in report.items() if k!='traces'},ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'dashboard.html').write_text(dashboard(report),encoding='utf-8')
    (out/'evidence-audit.json').write_text(json.dumps(report['evidence_audit'],indent=2),encoding='utf-8')
    with (out/'traces.jsonl').open('w',encoding='utf-8') as stream:
        for trace in report.get('traces',[]):stream.write(json.dumps(trace,ensure_ascii=False)+'\n')
    flat=[]
    for s in report['summary']:
        flat.append({**{k:v for k,v in s.items() if k!='metrics'},**s['metrics']})
    with (out/'summary.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(flat[0]));writer.writeheader();writer.writerows(flat)
    with (out/'questions.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        rows=[{**{k:v for k,v in r.items() if k not in ('metrics','retrieved')},
               'retrieved':' | '.join(r['retrieved']),**(r['metrics'] or {})} for r in report['rows']]
        fields=list(dict.fromkeys(k for row in rows for k in row))
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader();writer.writerows(rows)


def worker(args):
    from backend import accounts,collaboration as teams
    from backend.runtime_paths import ROOT_DATA_DIR,account_scope
    from backend.evaluation.team_dataset import corpus,fingerprint,KS,VERSION
    from backend.evaluation.ranking_metrics import score,bootstrap
    from backend.team_retrieval import POLICY,CANDIDATES,CONTEXT_BUDGET
    from backend import team_semantic
    if args.semantic_model:
        if not team_semantic.available():raise RuntimeError('Requested local semantic runtime/model is unavailable')
        team_semantic.verify_files(team_semantic.model_dir())
    from backend.evaluation.team_legacy import search as legacy
    from backend.evaluation.team_round6 import search as round6
    from backend.evaluation.team_passage_v3 import search as passage_v3
    if not ROOT_DATA_DIR.resolve().is_relative_to(ROOT/'build'):
        raise RuntimeError('Evaluation data must be inside disposable build directory')
    account=accounts.register('Synthetic RAG Owner','synthetic-evaluation-only')
    rows=[];traces=[];loaded=0;ingestion=[]
    with account_scope(account['id']):
        for noise in args.noise.split(','):
            # FTS5 BM25 uses table-wide statistics: isolate noise corpora.
            with patch('backend.runtime_paths.ROOT_DATA_DIR', ROOT_DATA_DIR/noise):
                org=teams.create_org('Synthetic RAG '+noise);space=org['space_id'];mapping={};reverse={}
                docs,cases=corpus(max(args.scales),noise);loaded=0
                for scale in sorted(args.scales):
                    ingestion_start=time.perf_counter()
                    # Fixture ingestion is batched; search below uses normal production
                    # transactions. We do not measure or claim ingestion throughput.
                    for start in range(loaded,scale,100):
                        with teams.transaction() as db:
                            @contextmanager
                            def fixture_transaction():
                                yield db
                            with patch.object(teams,'transaction',fixture_transaction):
                                for doc in docs[start:min(scale,start+100)]:
                                    identity=UUID(hashlib.sha256((noise+':'+doc['id']).encode()).hexdigest()[:32])
                                    with patch.object(teams,'uuid4',return_value=identity):
                                        saved=teams.save_document(space,doc['title'],doc['body'])
                                    mapping[doc['id']]=saved['id'];reverse[saved['id']]=doc['id']
                        if len(reverse)%1000==0:print(f'loaded synthetic {noise} / {len(reverse)}',flush=True)
                    loaded=scale
                    with teams.transaction() as db:
                        storage={'database_bytes':db.execute('PRAGMA page_count').fetchone()[0]*db.execute('PRAGMA page_size').fetchone()[0]}
                        try:storage['table_bytes']={row[0]:row[1] for row in db.execute('SELECT name,sum(pgsize) FROM dbstat GROUP BY name')}
                        except sqlite3.OperationalError:storage['table_bytes']=None
                    ingestion.append({'noise':noise,'scale':scale,'incremental_seconds':time.perf_counter()-ingestion_start,**storage})
                    for index,case in enumerate(cases):
                        strategies=[('round5',legacy)] if args.baseline_only else [('round5',legacy),('round6',round6),('passage_v3',passage_v3),('current',teams.search)]
                        if index%2:strategies.reverse()
                        for name,search in strategies:
                            production_detail={}
                            started=time.perf_counter();production=search(space,case['query'],8,diagnostics=production_detail) if name in ('current','passage_v3') else search(space,case['query'],8);production_ms=(time.perf_counter()-started)*1000
                            diagnostics={}
                            started=time.perf_counter()
                            results=search(space,case['query'],max(KS),diagnostics=diagnostics) if name=='current' else search(space,case['query'],max(KS))
                            elapsed=(time.perf_counter()-started)*1000
                            repeat_ms=None
                            if name=='current':
                                started=time.perf_counter();repeated=search(space,case['query'],8);repeat_ms=(time.perf_counter()-started)*1000
                                if [r['id'] for r in repeated]!=[r['id'] for r in production]:raise RuntimeError('Repeated query returned different sources')
                            if [r['id'] for r in production]!=[r['id'] for r in results[:8]]:raise RuntimeError('K prefix consistency failed')
                            ids=[reverse[r['id']] for r in results]
                            candidate_ids=[reverse[identity] for identity in diagnostics.get('candidate_ids',[])]
                            relevant=set(case['grades'])
                            candidate_recall=len(relevant&set(candidate_ids))/len(relevant) if relevant and name=='current' else None
                            traces.append({'strategy':name,'scale':scale,'noise':noise,'id':case['id'],'query':case['query'],
                                           'grades':case['grades'],'required_facts':case['facts'],
                                           'diagnostics':diagnostics,'production_k8_diagnostics':production_detail,'candidate_logical_ids':candidate_ids,
                                           'results':[{'logical_id':reverse[r['id']],**r} for r in results]})
                            for k in KS:
                                context='\n'.join(r['text'] for r in results[:k]);facts=case['facts']
                                covered=sum(fact in context for fact in facts)
                                rows.append({'strategy':name,'scale':scale,'noise':noise,'k':k,'id':case['id'],'cluster':case['cluster'],
                                             'kind':case['kind'],'partition':case['partition'],'query':case['query'],'retrieved':ids[:k],
                                             'metrics':score(ids,case['grades'],k),'duration_ms':round(elapsed,3),
                                             'k8_duration_ms':round(production_ms,3),'k8_cache_hit':production_detail.get('cache_hit'),'candidate_recall':candidate_recall,
                                             'repeat_k8_ms':round(repeat_ms,3) if repeat_ms is not None else None,
                                             'payload_chars':len(json.dumps(production,ensure_ascii=False)) if k==8 else len(json.dumps(results[:k],ensure_ascii=False)),
                                             'evidence_recall':covered/len(facts) if facts else None,
                                             'context_answerability':float(covered==len(facts)) if facts else None})
                    print(f'completed synthetic {noise} / {scale}',flush=True)
    legacy_hash=hashlib.sha256((ROOT/'backend/evaluation/team_legacy.py').read_bytes().replace(b'\r\n',b'\n')).hexdigest()
    report={'version':VERSION,'generated_at':datetime.now(timezone.utc).isoformat(),'dataset_sha256':fingerprint(),'legacy_sha256':legacy_hash,
            'baseline_commit':'52032a2','scales':args.scales,'noise':args.noise.split(','),'ks':list(KS),
            'previous_sha256':{path:hashlib.sha256((ROOT/path).read_bytes().replace(b'\r\n',b'\n')).hexdigest() for path in
                ('backend/evaluation/team_round6.py','backend/evaluation/team_round6_retrieval.py','backend/evaluation/team_passage_v3.py','backend/evaluation/team_passage_v3_retrieval.py')},
            'retrieval_policy':POLICY,'candidate_limit':CANDIDATES,'context_budget':CONTEXT_BUDGET,
            'retrieval_source_sha256':hashlib.sha256((ROOT/'backend/team_retrieval.py').read_bytes().replace(b'\r\n',b'\n')).hexdigest(),
            'source_files_sha256':{path:hashlib.sha256((ROOT/path).read_bytes().replace(b'\r\n',b'\n')).hexdigest() for path in
                ('backend/collaboration.py','backend/team_retrieval.py','backend/team_retrieval_cache.py','backend/team_semantic.py','backend/team_index.py','backend/ai_quality.py','scripts/evaluate_team_rag.py',
                 'backend/evaluation/team_dataset.py','backend/evaluation/team_round6.py','backend/evaluation/team_round6_retrieval.py',
                 'backend/evaluation/team_passage_v3.py','backend/evaluation/team_passage_v3_retrieval.py','backend/evaluation/team_report.py','backend/evaluation/team_evidence.py','qa/team-rag-baseline.json')},
            'environment':{'python':platform.python_version(),'sqlite':sqlite3.sqlite_version,'os':platform.system(),'release':platform.release(),'machine':platform.machine(),
                'onnxruntime':importlib.metadata.version('onnxruntime') if team_semantic.available() else None,
                'tokenizers':importlib.metadata.version('tokenizers') if team_semantic.available() else None},
            'trace_file':'traces.jsonl',
            'ingestion':ingestion,'previous_commit':'d7ceab1',
            'local_semantic':{'enabled':team_semantic.available(),'model':team_semantic.MODEL_ID,'revision':team_semantic.REVISION,'dimension':384,
                              'model_sha256':team_semantic.FILES[team_semantic.INFERENCE_FILE][1],
                              'encoding_profile':team_semantic.ENCODING_PROFILE,'semantic_policy':team_semantic.POLICY},
            'paid_model_calls':False,'offline_network_blocked':True,'real_user_data_used':False,'answer_faithfulness':'not_evaluated','rows':rows,'traces':traces,'summary':summarize(rows),
            'limits':['Synthetic templates share structure across partitions; not independent real-user validation.',
                      'Lexical retrieval with optional local E5 fallback for weak cross-script matches; no generated answers. Query coverage and similarity are not confidence probabilities.',
                      'Evidence recall is exact gold-fact text coverage in retrieved excerpts, not semantic faithfulness.',
                      'Latency includes authorization, SQLite connection/search and audit writes; one local process, no load test.',
                      'K8 is a separate call before the K20 diagnostic call. K8 cache-hit state is recorded; K20 can reuse cached results. Model initialization is included if it occurs in the measured call.',
                      'Database bytes include all strategies audit writes; no historical disk-size or ingestion-speed comparison is claimed.',
                      'Synthetic ingestion batches 100 production save_document calls per transaction; ingestion throughput is not evaluated.',
                      'No-answer nonempty retrieval is a diagnostic, not by itself proof of a hallucinated answer.',
                      'K=8 matches the current team Agent retrieval tool; precision uses fixed K even with fewer results.']}
    report['cluster_bootstrap_at_8']=[]
    for s in report['summary']:
        if s['dimension']=='overall' and s['k']==8:
            sample=[{'cluster':r['cluster'],**r['metrics'],'evidence_recall':r['evidence_recall']} for r in rows
                    if r['metrics'] and r['k']==8 and all(r[f]==s[f] for f in ('strategy','scale','noise'))]
            report['cluster_bootstrap_at_8'].append({k:s[k] for k in ('strategy','scale','noise')}|
                {'intervals':bootstrap(sample,('precision','recall','hit','mrr_at_k','ndcg','evidence_recall'))})
    from backend.evaluation.team_evidence import audit
    report['evidence_audit']=audit(traces)
    if args.check:
        baseline=json.loads((ROOT/'qa/team-rag-baseline.json').read_text(encoding='utf-8'))
        report['acceptance']=acceptance(report,baseline)
    out=Path(args.output);write_report(report,out)
    if args.check and not report['acceptance']['passed']:raise RuntimeError('Team RAG quality regression: '+str(report['acceptance']['failures']))
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',default='build/team-rag')
    parser.add_argument('--scales',default='100,1000,5000,10000');parser.add_argument('--noise',choices=('low','high','low,high'),default='low,high')
    parser.add_argument('--semantic-model',type=Path,help='Enable pinned local embeddings from this directory; default benchmark isolates lexical speed')
    parser.add_argument('--baseline-only',action='store_true');parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    parser.add_argument('--check',action='store_true',help='Enforce frozen qa/team-rag-baseline.json')
    args=parser.parse_args()
    os.environ['PM_TEAM_SEMANTIC']='auto' if args.semantic_model else 'off'
    if args.semantic_model:os.environ['PM_TEAM_MODEL_DIR']=str(args.semantic_model.resolve())
    args.scales=[int(n) for n in args.scales.split(',')]
    if not args.scales or any(n<100 or n>10000 for n in args.scales):parser.error('scales must be between 100 and 10000')
    out=Path(args.output).resolve()
    if not out.is_relative_to(ROOT/'build'):parser.error('output must be inside build/')
    out.mkdir(parents=True,exist_ok=True);args.output=str(out)
    if args.worker:
        def deny_network(event,arguments):
            if event in ('socket.connect','socket.sendto'):raise RuntimeError('Offline evaluation blocks network access')
        sys.addaudithook(deny_network)
        worker(args);return
    with tempfile.TemporaryDirectory(prefix='team-rag-',dir=ROOT/'build') as temporary:
        env={**os.environ,'PM_DATA_DIR':str(Path(temporary)/'data'),'PM_SERVER_MODE':'1','PM_APP_HOME':temporary,'PM_SKILLS_DIR':str(Path(temporary)/'skills')}
        command=[sys.executable,str(Path(__file__).resolve()),'--worker','--output',str(out),'--scales',','.join(map(str,args.scales)),'--noise',args.noise]
        if args.semantic_model:command.extend(['--semantic-model',str(args.semantic_model.resolve())])
        if args.baseline_only:command.append('--baseline-only')
        if args.check:command.append('--check')
        subprocess.run(command,cwd=ROOT,env=env,check=True,timeout=1800)
    print(json.dumps({'report':str(out/'report.json'),'paid_model_calls':False}))


if __name__=='__main__':main()

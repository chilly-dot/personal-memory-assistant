"""Isolated multi-account service-layer load test; no HTTP/LAN throughput claim."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def percentile(values,p):
    values=sorted(values)
    return values[max(0,math.ceil(len(values)*p)-1)] if values else None


def worker(args):
    def source_hashes():
        return {p:hashlib.sha256((ROOT/p).read_bytes().replace(b'\r\n',b'\n')).hexdigest()
            for p in ('backend/collaboration.py','backend/team_retrieval.py','backend/team_retrieval_cache.py','backend/team_semantic.py','scripts/evaluate_team_concurrency.py')}
    initial_sources=source_hashes()
    def offline(event,values):
        if event in ('socket.connect','socket.sendto'):raise RuntimeError('Offline load test')
    sys.addaudithook(offline)
    from backend import accounts,collaboration as teams,team_semantic as semantic
    from backend.runtime_paths import ROOT_DATA_DIR,account_scope
    from backend.evaluation.team_dataset import corpus
    from backend.evaluation.team_evidence import verify_result
    if not ROOT_DATA_DIR.resolve().is_relative_to(ROOT/'build'):raise RuntimeError('Disposable data required')
    identities=[accounts.register('Synthetic load '+str(i),'synthetic-load-password')['id'] for i in range(4)]
    traces=[];summaries=[];cold=[]
    for scale in args.scales:
        docs,cases=corpus(scale-5,'high');sources={};mapping={}
        with account_scope(identities[0]):
            org=teams.create_org('Synthetic load scale '+str(scale));space=org['space_id']
            for identity in identities[1:]:
                token=teams.invite(org['id'],'viewer')['token']
                with account_scope(identity):teams.join(token)
            for start in range(0,len(docs),100):
                with teams.transaction() as db:
                    @contextmanager
                    def fixture_transaction():yield db
                    with patch.object(teams,'transaction',fixture_transaction):
                        for doc in docs[start:start+100]:
                            saved=teams.save_document(space,doc['title'],doc['body'])
                            mapping[doc['id']]=saved['id'];sources[saved['id']]=doc
            mutable=teams.save_document(space,'并发新鲜度记录','并发新鲜度记录：当前版本一。')
            mutations=[teams.save_document(space,'并发写入记录 '+str(i),'隔离的合成写入记录') for i in range(4)]
            foreign=teams.create_org('Synthetic private space')['space_id']
            private=teams.save_document(foreign,'并发隔离记录','不可跨空间读取的合成资料')
        facts=[c for c in cases if c['kind']=='fact']
        for count in args.workers:
            scenarios=['warm_shared','cold_distinct','mixed_read_write']
            if args.semantic:scenarios.append('warm_semantic')
            for scenario in scenarios:
                if scenario.startswith('warm'):
                    query='北方小组的值守补贴标准是什么？' if scenario=='warm_semantic' else facts[0]['query']
                    with account_scope(identities[0]):
                        started=time.perf_counter();teams.search(space,query,8)
                        cold.append({'scale':scale,'workers':count,'scenario':scenario,'warmup_ms':(time.perf_counter()-started)*1000})
                lock=threading.Lock();active=0;peak=0;barrier=threading.Barrier(count)
                def request(i):
                    nonlocal active,peak
                    if i<count:barrier.wait(timeout=60)
                    with lock:active+=1;peak=max(peak,active)
                    start=time.perf_counter();kind='read';error=None;detail={}
                    try:
                        if scenario=='mixed_read_write' and i%8==0:
                            kind='write'
                            with account_scope(identities[0]):
                                old=teams.read_document(mutations[i//8]['id'])
                                teams.save_document(space,old['title'],'隔离的合成内容 '+str(count)+str(i),old['id'],old['version'])
                        else:
                            identity=identities[i%len(identities)]
                            case=facts[0] if scenario=='warm_shared' else facts[i%len(facts)]
                            query='北方小组的值守补贴标准是什么？' if scenario=='warm_semantic' else case['query']
                            if scenario in ('cold_distinct','mixed_read_write'):
                                # Query-only alphabetic nonce avoids result reuse without inventing an ID constraint.
                                query+=' '+('x'*(i+2))+' batch'+('q'*count)+scenario
                            with account_scope(identity):result=teams.search(space,query,8,diagnostics=detail)
                            for row in result:
                                if row['space']!=space or row['id']==private['id']:raise ValueError('Scope leak')
                                verify_result(row,sources[row['id']])
                            gold=mapping['english-0'] if scenario=='warm_semantic' else mapping[next(iter(case['grades']))]
                            if gold not in [r['id'] for r in result]:raise ValueError('Gold source absent')
                    except Exception as exc:error=type(exc).__name__
                    finally:
                        with lock:active-=1
                    return {'scale':scale,'workers':count,'scenario':scenario,'request':i,'operation':kind,
                            'ms':round((time.perf_counter()-start)*1000,3),'error':error,'cache_hit':detail.get('cache_hit')}
                start=time.perf_counter()
                with ThreadPoolExecutor(max_workers=count) as pool:rows=list(pool.map(request,range(args.requests)))
                elapsed=time.perf_counter()-start;traces.extend(rows)
                durations=[r['ms'] for r in rows]
                summaries.append({'scale':scale,'workers':count,'scenario':scenario,'requests':len(rows),
                    'seconds':round(elapsed,3),'completed_rps':round(len(rows)/elapsed,3),
                    'success_rps':round(sum(not r['error'] for r in rows)/elapsed,3),
                    'p50_ms':percentile(durations,.5),'p95_ms':percentile(durations,.95),'p99_ms':percentile(durations,.99),
                    'errors':sum(r['error'] is not None for r in rows),'peak_inflight':peak,
                    'write_p95_ms':percentile([r['ms'] for r in rows if r['operation']=='write'],.95),
                    'cache_hits':sum(r['cache_hit'] is True for r in rows)})
                print(json.dumps(summaries[-1]),flush=True)
            # Freshness after completed writes and revocation is deterministic, not a sleep-based race.
            with account_scope(identities[0]):
                old=teams.read_document(mutable['id'])
                updated=teams.save_document(space,old['title'],'并发新鲜度记录：更新后的版本。',old['id'],old['version'])
            def fresh(identity):
                with account_scope(identity):
                    rows=teams.search(space,'并发新鲜度记录',8)
                    row=next(r for r in rows if r['id']==mutable['id'])
                    return row['version']==updated['version'] and '更新后的版本' in row['text']
            with ThreadPoolExecutor(max_workers=count) as pool:
                if not all(pool.map(fresh,identities*2)):raise RuntimeError('Completed write served stale results')
        print('completed scale '+str(scale),flush=True)
    if source_hashes()!=initial_sources:raise RuntimeError('Sources changed during benchmark; rerun')
    report={'label':args.label,'source_sha256':initial_sources,
        'runtime':{'python':sys.version.split()[0],'cpu_count':os.cpu_count()},'scales':args.scales,'workers':args.workers,
        'actual_local_semantic':args.semantic,'model_sha256':semantic.FILES[semantic.INFERENCE_FILE][1] if args.semantic else None,
        'semantic_policy':semantic.POLICY if args.semantic else None,
        'summary':summaries,'traces':traces,'warmups':cold,'offline_network_blocked':True,'paid_model_calls':False,
        'limits':['Threaded service entry points with live accounts and SQLite, not TCP/HTTPS or separate computers.',
                  'One process on this computer; short closed-loop batches, not sustained production capacity.',
                  'All latency samples include errors; error latency must not be read as successful speed.'],
        'acceptance':{'passed':all(s['errors']==0 for s in summaries)}}
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if args.check and not report['acceptance']['passed']:raise RuntimeError('Concurrency correctness failed')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scales',default='1000');parser.add_argument('--workers',default='1,4,8,16')
    parser.add_argument('--requests',type=int,default=32);parser.add_argument('--semantic',action='store_true')
    parser.add_argument('--label',default='current');parser.add_argument('--output',type=Path,default=Path('build/team-concurrency'))
    parser.add_argument('--check',action='store_true');parser.add_argument('--worker',action='store_true');args=parser.parse_args()
    args.scales=[int(x) for x in args.scales.split(',')];args.workers=[int(x) for x in args.workers.split(',')]
    if any(x<100 or x>10000 for x in args.scales) or any(x<1 or x>16 for x in args.workers) or not 16<=args.requests<=256:parser.error('Bounded scales100..10000/workers1..16/requests16..256 required')
    if max(args.workers)>args.requests:parser.error('Requests must cover workers')
    args.output=args.output.resolve()
    if not args.output.is_relative_to(ROOT/'build'):parser.error('Output must be in build/')
    if args.worker:return worker(args)
    with tempfile.TemporaryDirectory(prefix='concurrency-',dir=ROOT/'build') as home:
        env={**os.environ,'PM_DATA_DIR':str(Path(home)/'data'),'PM_APP_HOME':home,'PM_SKILLS_DIR':str(Path(home)/'skills'),
             'PM_SERVER_MODE':'1','PM_TEAM_SEMANTIC':'auto' if args.semantic else 'off'}
        cmd=[sys.executable,str(Path(__file__).resolve()),'--worker','--scales',','.join(map(str,args.scales)),
             '--workers',','.join(map(str,args.workers)),'--requests',str(args.requests),'--label',args.label,'--output',str(args.output)]
        if args.semantic:cmd.append('--semantic')
        if args.check:cmd.append('--check')
        subprocess.run(cmd,cwd=ROOT,env=env,check=True,timeout=1800)


if __name__=='__main__':main()

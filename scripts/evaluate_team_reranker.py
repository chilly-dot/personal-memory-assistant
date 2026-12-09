"""Offline baseline/pair-reranker comparison, including frozen unseen topics."""
import argparse,hashlib,importlib.metadata,json,platform,statistics,sys,time
from unittest.mock import patch
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--check',action='store_true')
    parser.add_argument('--output',type=Path,default=ROOT/'build/team-reranker');args=parser.parse_args()
    out=args.output.resolve()
    if not out.is_relative_to(ROOT/'build'):parser.error('Output must be inside build/')
    def offline(event,args):
        if event in ('socket.connect','socket.sendto'):raise RuntimeError('Offline reranking evaluation')
    sys.addaudithook(offline)
    from backend import team_semantic as sem
    from backend.team_reranker import Scorer,MODEL_ID,REVISION,promote,SEMANTIC_GAP
    from backend import team_reranker as ranking
    from backend.evaluation.team_cross_language import dataset as original
    from backend.evaluation.team_language_challenge import dataset as challenge
    from backend.evaluation.team_rerank_holdout import dataset as heldout,fingerprint
    from backend.evaluation.ranking_metrics import score
    source_files=('backend/team_semantic.py','backend/team_reranker.py','backend/evaluation/team_rerank_holdout.py','scripts/evaluate_team_reranker.py')
    source_hash={p:hashlib.sha256((ROOT/p).read_bytes().replace(b'\r\n',b'\n')).hexdigest() for p in source_files}
    frozen=json.loads((ROOT/'qa/team-rerank-holdout-baseline.json').read_text())
    assert frozen['dataset_sha256']==fingerprint()
    from backend.evaluation.team_dataset import dataset as full
    def directional():
        docs,cases=full()
        return [d for d in docs if d['id'].startswith('english-')],[c for c in cases if c['kind']=='semantic_gap']
    start=time.perf_counter();scorer=Scorer();initialization_ms=(time.perf_counter()-start)*1000;traces=[];summary=[]
    for label,fixture in [('original',original),('challenge',challenge),('heldout',heldout),('directional',directional)]:
        docs,cases,*_=fixture();sources={d['id']:d for d in docs}
        documents=[dict(d,space=label,version=1) for d in docs]
        for case in cases:
            matches=sem.search(documents,case['query'],20)
            candidate=matches[:10];passages=[sources[m['id']]['title']+'\n'+sources[m['id']]['body'][slice(*m['span'])] for m in candidate]
            start=time.perf_counter();values=scorer.scores(case['query'],passages);duration=(time.perf_counter()-start)*1000
            indexes=sorted(range(len(candidate)),key=lambda i:(-values[i],i))
            unconditional=[candidate[i] for i in indexes]+matches[10:]
            eligible=len(matches)>=2 and matches[0]['semantic_score']-matches[1]['semantic_score']<=SEMANTIC_GAP
            reranked,changed=promote(matches,values) if eligible else (matches,False)
            with patch.object(ranking,'_scorers',{ranking.model_dir():scorer}):
                actual=ranking.rerank(documents,case['query'],matches)
            assert [m['id'] for m in actual]==[m['id'] for m in reranked]
            ids=[m['id'] for m in matches];after=[m['id'] for m in reranked];raw=[m['id'] for m in unconditional]
            context='\n'.join(sources[m['id']]['body'][slice(*m['span'])] for m in reranked[:8])
            facts=[case['fact']] if 'fact' in case else case['facts']
            if not all(fact in context for fact in facts):raise RuntimeError('Required source evidence absent: '+case['id'])
            traces.append({'dataset':label,'id':case['id'],'query':case['query'],'grades':case['grades'],
                'before':ids,'after':after,'unconditional':raw,'eligible':eligible,'promoted':changed,
                'semantic_gap':matches[0]['semantic_score']-matches[1]['semantic_score'] if len(matches)>1 else None,
                'pair_logits':dict(zip([m['id'] for m in candidate],values)),
                'rerank_ms':duration,'selective_rerank_ms':duration if eligible else 0.,
                'metrics':{str(k):{'before':score(ids,case['grades'],k),'after':score(after,case['grades'],k),'unconditional':score(raw,case['grades'],k)} for k in (1,3,5,8,10,20)}})
        rows=[r for r in traces if r['dataset']==label]
        for k in (1,3,5,8,10,20):
            summary.append({'dataset':label,'k':k,'questions':len(rows),
                **{strategy:{m:statistics.fmean(r['metrics'][str(k)][strategy][m] for r in rows) for m in ('precision','recall','hit','mrr_at_k','ndcg')} for strategy in ('before','after','unconditional')}})
        print(json.dumps([r for r in summary if r['dataset']==label and r['k'] in (1,8)]),flush=True)
    failures=[]
    for row in summary:
        for metric,value in row['before'].items():
            if row['after'][metric]+1e-12<value:failures.append([row['dataset'],row['k'],metric])
    if not any(r['after']['hit']>r['before']['hit'] for r in summary if r['k']==1):failures.append('No first-rank improvement')
    calibration=[]
    for gap in (.005,.01,.02):
        hits=pairs=0
        for row in traces:
            if row['dataset'] not in ('original','challenge'):continue
            ids=row['before'];allowed=row['semantic_gap'] is not None and row['semantic_gap']<=gap
            values=[row['pair_logits'][ident] for ident in ids[:10]]
            ordered,_=promote([{'id':ident} for ident in ids],values) if allowed else ([{'id':ident} for ident in ids],False)
            hits+=ordered[0]['id'] in row['grades'];pairs+=len(values) if allowed else 0
        calibration.append({'semantic_gap':gap,'questions':40,'hit_at_1':hits/40,'pairs':pairs})
    rank_hash={label:hashlib.sha256(json.dumps({r['id']:r['after'][:8] for r in traces if r['dataset']==label},sort_keys=True,separators=(',',':')).encode()).hexdigest() for label in ('original','challenge','heldout','directional')}
    if args.check:
        expected=json.loads((ROOT/'qa/team-reranker-baseline.json').read_text())
        if rank_hash!=expected['rank_sha256']:failures.append('Frozen production reranking mismatch')
        if expected['semantic_gap']!=SEMANTIC_GAP or expected['pair_margin']!=ranking.PAIR_MARGIN:failures.append('Unexpected selection policy')
    report={'model':MODEL_ID,'revision':REVISION,'candidate_limit':10,'model_initialization_ms':initialization_ms,'summary':summary,'traces':traces,
        'model_sha256':ranking.FILES['model.onnx'][1],
        'runtime':{'processor':platform.processor(),'platform':sys.platform,'python':platform.python_version(),
                   **{name:importlib.metadata.version(name) for name in ('onnxruntime','numpy','tokenizers')}},
        'source_sha256':source_hash,
        'rank_sha256':rank_hash,'semantic_gap':SEMANTIC_GAP,'pair_margin':ranking.PAIR_MARGIN,
        'development_only_gap_calibration':calibration,
        'acceptance':{'passed':not failures,'failures':failures},
        'heldout_sha256':fingerprint(),'paid_model_calls':False,'offline_network_blocked':True,
        'limits':['Synthetic development and new-topic template set, not blinded natural-user evaluation.','Direct semantic retrieval plus reranking; strong lexical routing is evaluated separately before production adoption.','Pair logits are not calibrated answer confidence.']}
    if source_hash!={p:hashlib.sha256((ROOT/p).read_bytes().replace(b'\r\n',b'\n')).hexdigest() for p in source_files}:raise RuntimeError('Sources changed during evaluation')
    out.mkdir(parents=True,exist_ok=True)
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    if failures:raise RuntimeError('Selective reranking regressed: '+str(failures))


if __name__=='__main__':main()

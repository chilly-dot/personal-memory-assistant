"""Actual local model cold/restart replay, disposable synthetic data only."""
import argparse,hashlib,json,sys,tempfile,time
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,default=ROOT/'build/team-vector-cache');args=parser.parse_args()
    out=args.output.resolve()
    if not out.is_relative_to(ROOT/'build'):parser.error('Output must be inside build/')
    def offline(event,args):
        if event in ('socket.connect','socket.sendto'):raise RuntimeError('Offline cache evaluation')
    sys.addaudithook(offline)
    from backend import team_semantic as semantic
    from backend.evaluation.team_cross_language import dataset
    docs,cases,_=dataset();trials=[]
    with tempfile.TemporaryDirectory(prefix='vector-restart-',dir=ROOT/'build') as home:
        for phase in ('no-disk','populate','restart'):
            documents=[dict(d,space='synthetic',version=1) for d in docs]
            if phase!='no-disk':documents=[dict(d,_vector_cache_root=home) for d in documents]
            start=time.perf_counter();model=semantic.Encoder(semantic.model_dir());init=(time.perf_counter()-start)*1000
            counts={'query':0,'passage':0};encode=model.encode
            def instrument(texts):
                for text in texts:counts['query' if text.startswith('query: ') else 'passage']+=1
                return encode(texts)
            detail={};start=time.perf_counter()
            with patch.object(model,'encode',side_effect=instrument),patch.object(semantic,'encoder',return_value=model):
                found=semantic.search(documents,cases[0]['query'],8,detail)
            elapsed=(time.perf_counter()-start)*1000
            signature=[(r['id'],r['span'],r['semantic_score']) for r in found]
            trials.append({'phase':phase,'model_initialization_ms':init,'search_ms':elapsed,'encodes':counts,
                           'rank_and_evidence':signature,'diagnostics':detail,
                           'cache_file_bytes':sum(p.stat().st_size for p in Path(home).glob('team-vector-cache.sqlite3*'))})
            print(json.dumps({k:v for k,v in trials[-1].items() if k not in ('rank_and_evidence','diagnostics')}),flush=True)
            if phase=='restart' and counts['passage']!=0:raise RuntimeError('Restart recomputed document vectors')
            del model,encode
        assert all(t['rank_and_evidence']==trials[0]['rank_and_evidence'] for t in trials)
    report={'policy':semantic.POLICY,'trials':trials,'paid_model_calls':False,'offline_network_blocked':True,
            'sources':{f:hashlib.sha256((ROOT/f).read_bytes().replace(b'\r\n',b'\n')).hexdigest() for f in ('backend/team_semantic.py','backend/team_vector_cache.py')},
            'acceptance':{'passed':True},'limits':['One fixed synthetic query over 1012 sources; direct semantic entry point, not HTTP capacity or all-query latency.','Model initialization reported separately, warm disk refers to a new encoder instance, not a physical machine reboot.']}
    out.mkdir(parents=True,exist_ok=True)
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')


if __name__=='__main__':main()

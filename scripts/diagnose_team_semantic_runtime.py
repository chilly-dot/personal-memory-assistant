"""Offline synthetic vector probes for CPU graph-optimization differences."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'build/team-runtime-probe');args=parser.parse_args()
    output=args.output.resolve()
    if not output.is_relative_to(ROOT/'build'):parser.error('Output must be inside build/')
    def offline(event,args):
        if event in ('socket.connect','socket.sendto'):raise RuntimeError('Offline CPU probe')
    sys.addaudithook(offline)
    import onnxruntime as ort
    from backend import team_semantic as semantic
    from backend.evaluation.team_cross_language import dataset as original
    from backend.evaluation.team_language_challenge import dataset as challenge
    factory=ort.InferenceSession;profiles=[]
    for label,level in [('disabled',ort.GraphOptimizationLevel.ORT_DISABLE_ALL),
                        ('basic',ort.GraphOptimizationLevel.ORT_ENABLE_BASIC),
                        ('extended',ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED),
                        ('all',ort.GraphOptimizationLevel.ORT_ENABLE_ALL)]:
        def session(path,sess_options,providers):
            sess_options.graph_optimization_level=level
            return factory(path,sess_options=sess_options,providers=providers)
        with patch.object(ort,'InferenceSession',side_effect=session):model=semantic.Encoder(semantic.model_dir())
        texts=[]
        for name,fixture in [('original',original),('challenge',challenge)]:
            docs,cases,_=fixture()
            for doc in docs:
                if '-noise-' in doc['id']:continue
                _,pieces=model._prepare(doc)
                texts.extend((name+'/'+doc['id']+'/'+str(i),text) for i,text in enumerate(pieces))
            texts.extend((name+'/'+q['id'],'query: '+q['query']) for q in cases)
        vectors=model.encode([t for _,t in texts])
        rows=[{'id':key,'vector':vector.tolist()} for (key,_),vector in zip(texts,vectors)]
        profiles.append({'graph':label,'vectors':rows,'vectors_sha256':hashlib.sha256(vectors.tobytes()).hexdigest()})
        print(json.dumps({'graph':label,'vectors':len(rows),'sha256':profiles[-1]['vectors_sha256']}),flush=True)
        del model
    report={'runtime':{'python':platform.python_version(),'processor':platform.processor(),
                       **{name:importlib.metadata.version(name) for name in ('numpy','onnxruntime','tokenizers')}},
            'model_sha256':semantic.FILES[semantic.INFERENCE_FILE][1],'inference_file':semantic.INFERENCE_FILE,'profiles':profiles,
            'paid_model_calls':False,'offline_network_blocked':True,'data':'Synthetic fixed bilingual seed passages and questions only'}
    output.mkdir(parents=True,exist_ok=True)
    (output/'report.json').write_text(json.dumps(report,indent=2),encoding='utf8')


if __name__=='__main__':main()

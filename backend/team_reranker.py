"""Optional, local-only query/passage scoring; experimental until evaluated."""
import hashlib
import importlib.util
import os
import sys
from collections import OrderedDict
from pathlib import Path
from threading import RLock

MODEL_ID='cross-encoder/mmarco-mMiniLMv2-L12-H384-v1'
REVISION='1427fd652930e4ba29e8149678df786c240d8825'
FILES={
    'model.onnx':('onnx/model.onnx','3e9a03ed1e966f7c5288dd4230e3d6a9bf5e3a170a06f1f4241c5bca12c6487c'),
    'tokenizer.json':('tokenizer.json','62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626'),  # gitleaks:allow -- SHA256 of the public tokenizer artifact, not a credential
}
POLICY='team-mmarco-pair-fp32-v1'
SEMANTIC_GAP=.005
PAIR_MARGIN=2.
_scorers={}
_lock=RLock()


def model_dir():
    default=Path(__file__).resolve().parents[1]/'models/team-reranker'
    if getattr(sys,'frozen',False):default=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData/Local')/'PersonalMemory/models/team-reranker'
    return Path(os.environ.get('PM_TEAM_RERANK_MODEL_DIR') or default).resolve()


def available():
    return os.environ.get('PM_TEAM_RERANK','auto')!='off' and all((model_dir()/n).is_file() for n in FILES) and all(importlib.util.find_spec(n) for n in ('onnxruntime','tokenizers'))


class Scorer:
    def __init__(self,directory=None):
        directory=directory or model_dir()
        for name,(_,expected) in FILES.items():
            with (directory/name).open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
            if actual!=expected:raise ValueError('Unverified local reranker')
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        ort.disable_telemetry_events()
        options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
        options.use_deterministic_compute=True;options.graph_optimization_level=ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
        self.session=ort.InferenceSession(str(directory/'model.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
        self.tokenizer=Tokenizer.from_file(str(directory/'tokenizer.json'))
        self.tokenizer.enable_truncation(max_length=512)
        self.lock=RLock();self.np=np;self.cache=OrderedDict()

    def scores(self,query,passages):
        # Individual pairs keep tensor shape independent of neighbouring inputs.
        values=[];np=self.np
        with self.lock:
            for passage in passages:
                key=hashlib.sha256((query+'\0'+passage).encode()).hexdigest()
                if key in self.cache:
                    self.cache.move_to_end(key);values.append(self.cache[key]);continue
                encoded=self.tokenizer.encode(query,passage)
                feed={'input_ids':np.asarray([encoded.ids],dtype=np.int64),
                      'attention_mask':np.asarray([encoded.attention_mask],dtype=np.int64),
                      'token_type_ids':np.asarray([encoded.type_ids],dtype=np.int64)}
                output=self.session.run(None,{i.name:feed[i.name] for i in self.session.get_inputs()})[0]
                value=float(output.reshape(-1)[0])
                if not np.isfinite(value):raise ValueError('Invalid reranker output')
                value=round(value,6);values.append(value);self.cache[key]=value
                while len(self.cache)>8192:self.cache.popitem(last=False)
        return values


def promote(matches,scores):
    """Move one well-separated candidate; retain all other source positions."""
    if len(scores)<2:return matches,False
    order=sorted(range(len(scores)),key=lambda i:(-scores[i],i));best=order[0]
    if best==0 or scores[best]<0 or scores[best]-scores[order[1]]<PAIR_MARGIN:return matches,False
    return [matches[best],*matches[:best],*matches[best+1:]],True


def rerank(documents,query,matches,diagnostics=None):
    if len(matches)<2 or matches[0]['semantic_score']-matches[1]['semantic_score']>SEMANTIC_GAP:
        if diagnostics is not None:diagnostics['rerank_status']='not_needed'
        return matches
    if not available():
        if diagnostics is not None:diagnostics['rerank_status']='model_missing_or_disabled'
        return matches
    directory=model_dir()
    with _lock:
        if directory not in _scorers:_scorers[directory]=Scorer(directory)
        scorer=_scorers[directory]
    sources={d['id']:d for d in documents};selected=matches[:10]
    passages=[sources[m['id']]['title']+'\n'+sources[m['id']]['body'][slice(*m['span'])] for m in selected]
    values=scorer.scores(query,passages);result,changed=promote(matches,values)
    if diagnostics is not None:diagnostics.update(rerank_policy=POLICY,rerank_pairs=len(selected),rerank_promoted=changed,
                                                rerank_status='promoted' if changed else 'kept_baseline')
    return result

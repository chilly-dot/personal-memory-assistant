"""Optional local cross-script fallback. No downloads, remote code or API calls.

Lexical results retain priority. Numeric embeddings are cached by space, document
version and source hash; cached entries never grant access to a document.
"""
from collections import OrderedDict
from contextlib import closing
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import sys
from threading import RLock

MODEL_ID='intfloat/multilingual-e5-small'
REVISION='614241f622f53c4eeff9890bdc4f31cfecc418b3'
FILES={
    'model.onnx':('onnx/model_qint8_avx512_vnni.onnx','dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88'),
    'tokenizer.json':('tokenizer.json','0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39'),  # gitleaks:allow -- public artifact SHA256, not a credential
    'model-portable.onnx':(None,'572f37235c3c4169d8a27dbf7e9dfb669faecad3dc1eca653144cb6b15a00965'),
}
INFERENCE_FILE='model-portable.onnx'
POLICY='team-local-e5-portable-v3'
ENCODING_PROFILE={'batch_size':1,'padding':'per-passage','deterministic_compute':True,
                  'matrix_precision':'fp32-from-source-quantized-weights','graph_optimization':'extended',
                  'intra_op_threads':2,'inter_op_threads':1,
                  'similarity':'float64-reduction-rounded-6','tie_break':'source-content-sha256-then-id'}
CACHE_BYTES=32*1024*1024
_models={}
_model_lock=RLock()


def model_dir():
    default=Path(__file__).resolve().parents[1]/'models/team-e5'
    if getattr(sys,'frozen',False):
        default=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData/Local')/'PersonalMemory/models/team-e5'
    return Path(os.environ.get('PM_TEAM_MODEL_DIR') or default).resolve()


def available():
    return (os.environ.get('PM_TEAM_SEMANTIC','auto')!='off' and
            all((model_dir()/name).is_file() for name in FILES) and
            all(importlib.util.find_spec(name) is not None for name in ('onnxruntime','tokenizers')))


def opposite_script(query,text):
    """Han/Latin fallback routing; mixed queries can retrieve either script."""
    q_han=bool(re.search(r'[\u3400-\u9fff]',query))
    han=len(re.findall(r'[\u3400-\u9fff]',text))
    latin=len(re.findall(r'[a-zA-Z]',text))
    if q_han and re.search(r'[a-zA-Z]{3,}',query):
        return han>0 or latin>=8
    return latin>=8 and latin>2*han if q_han else bool(re.search('[a-zA-Z]',query)) and han>latin/2


def verify_files(directory):
    for name,(_,expected) in FILES.items():
        with (directory/name).open('rb') as file:actual=hashlib.file_digest(file,'sha256').hexdigest()
        if actual!=expected:raise ValueError('Local semantic model checksum mismatch')


class Encoder:
    def __init__(self,directory):
        verify_files(directory)
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        ort.disable_telemetry_events()
        options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
        options.use_deterministic_compute=True
        options.graph_optimization_level=ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
        self.session=ort.InferenceSession(str(directory/INFERENCE_FILE),sess_options=options,providers=['CPUExecutionProvider'])
        self.tokenizer=Tokenizer.from_file(str(directory/'tokenizer.json'))
        pad=self.tokenizer.token_to_id('<pad>')
        if pad is None:pad=self.tokenizer.token_to_id('[PAD]')
        self.tokenizer.enable_padding(pad_id=pad if pad is not None else 0)
        self.tokenizer.enable_truncation(max_length=512)
        self.lock=RLock();self.cache=OrderedDict();self.cache_bytes=0;self.np=np;self.query_cache=OrderedDict()

    def encode(self,texts):
        """A passage must not change when other passages enter/leave the cache.

        The portable graph removes dynamic activation quantization. Singleton
        inference additionally keeps padding and reduction shapes independent
        of cache hits, peer passages and document processing order.
        """
        np=self.np
        with self.lock:
            query_key=hashlib.sha256(texts[0].encode()).hexdigest() if len(texts)==1 and texts[0].startswith('query: ') else None
            if query_key in self.query_cache:
                self.query_cache.move_to_end(query_key);return self.query_cache[query_key].copy()
            vectors=[]
            for text in texts:
                encoding=self.tokenizer.encode(text)
                values={'input_ids':np.asarray([encoding.ids],dtype=np.int64),
                        'attention_mask':np.asarray([encoding.attention_mask],dtype=np.int64),
                        'token_type_ids':np.asarray([encoding.type_ids],dtype=np.int64)}
                output=self.session.run(None,{v.name:values[v.name] for v in self.session.get_inputs()})[0]
                mask=values['attention_mask'][...,None]
                pooled=(output*mask).sum(axis=1,dtype=np.float64)/np.maximum(mask.sum(axis=1),1)
                vectors.append((pooled/np.maximum(np.linalg.norm(pooled,axis=1,keepdims=True),1e-12)).astype(np.float32))
            result=np.concatenate(vectors) if vectors else np.empty((0,384),dtype=np.float32)
            if query_key:
                self.query_cache[query_key]=result.copy()
                while len(self.query_cache)>256:self.query_cache.popitem(last=False)
            return result

    def _prepare(self,doc):
        self.tokenizer.enable_truncation(max_length=64)
        title=self.tokenizer.decode(self.tokenizer.encode(doc['title']).ids,skip_special_tokens=True)
        self.tokenizer.enable_truncation(max_length=256,stride=32)
        try:
            encoded=self.tokenizer.encode(doc['body']);ranges=[]
            for window in [encoded,*encoded.overflowing]:
                offsets=[(a,b) for a,b in window.offsets if b>a]
                if offsets:
                    span=(min(a for a,b in offsets),max(b for a,b in offsets))
                    if span not in ranges:ranges.append(span)
        finally:self.tokenizer.enable_truncation(max_length=512)
        if not ranges:ranges=[(0,0)]
        return ranges,['passage: '+title+'\n'+doc['body'][a:b] for a,b in ranges]

    def _store(self,key,item):
        ranges,vectors=item;cost=vectors.nbytes+len(ranges)*16
        if cost>CACHE_BYTES:return
        while self.cache and self.cache_bytes+cost>CACHE_BYTES:
            _,(_,old)=self.cache.popitem(last=False);self.cache_bytes-=old.nbytes+len(old)*16
        self.cache[key]=item;self.cache_bytes+=cost

    def _batch(self,pending,stores):
        texts=[text for _,_,_,pieces in pending for text in pieces]
        vectors=self.np.concatenate([self.encode(texts[i:i+32]) for i in range(0,len(texts),32)])
        offset=0
        for doc,key,ranges,pieces in pending:
            item=(ranges,vectors[offset:offset+len(pieces)].copy());offset+=len(pieces)
            self._store(key,item)
            root=doc.get('_vector_cache_root')
            if root:stores[root].put(key,hashlib.sha256((doc['space']+'\n'+doc['id']).encode()).hexdigest(),item)
            yield doc,item,False

    def documents(self,documents):
        from .team_vector_cache import Store
        with self.lock:
            pending=[];count=0;stores={}
            try:
                for doc in documents:
                    root=doc.get('_vector_cache_root','')
                    key=(root,POLICY,FILES[INFERENCE_FILE][1],FILES['tokenizer.json'][1],
                         doc['space'],doc['id'],doc['version'],hashlib.sha256((doc['title']+'\n'+doc['body']).encode()).hexdigest())
                    if key in self.cache:
                        self.cache.move_to_end(key)
                        yield doc,self.cache[key],True
                        continue
                    if root:
                        if root not in stores:stores[root]=Store(root)
                        item=stores[root].get(key,len(doc['body']),self.np)
                        if item is not None:
                            self._store(key,item);yield doc,item,True
                            continue
                    ranges,texts=self._prepare(doc);pending.append((doc,key,ranges,texts));count+=len(texts)
                    if count>=32:
                        yield from self._batch(pending,stores);pending=[];count=0
                if pending:yield from self._batch(pending,stores)
            finally:
                for store in stores.values():store.close()

    def document(self,doc):
        with closing(self.documents([doc])) as rows:_,item,cached=next(rows)
        return item,cached


def encoder():
    directory=model_dir()
    with _model_lock:
        if directory not in _models:_models[directory]=Encoder(directory)
        return _models[directory]


def search(documents,query,k,diagnostics=None):
    """Called outside the team transaction; caller must recheck live access."""
    documents=[d for d in documents if d['body'].strip() and opposite_script(query,d['title']+'\n'+d['body'])]
    if not documents or not available():return []
    model=encoder();q=model.encode(['query: '+query])[0].astype(model.np.float64)
    ranked=[];hits=0
    for doc,(ranges,vectors),cached in model.documents(documents):
        hits+=cached
        scores=(vectors.astype(model.np.float64)*q).sum(axis=1)
        best=int(model.np.argmax(scores));similarity=float(scores[best])
        # E5 similarity is a ranking signal. An arbitrary absolute threshold
        # cannot establish that the source actually answers the question.
        content_key=hashlib.sha256((doc['title']+'\n'+doc['body']).encode()).hexdigest()
        ranked.append((content_key,{'id':doc['id'],'version':doc['version'],'semantic_score':round(similarity,6),
                                   'span':ranges[best]}))
    # Random database IDs must not choose between distinct equal-score sources.
    # IDs only distinguish byte-identical sources after the content tie-break.
    ranked.sort(key=lambda pair:(-pair[1]['semantic_score'],pair[0],pair[1]['id']))
    if diagnostics is not None:
        candidates=list(dict.fromkeys(diagnostics.get('candidate_ids',[])+[d['id'] for d in documents]))
        diagnostics.update(semantic_documents=len(documents),semantic_cache_hits=hits,semantic_policy=POLICY,
                           semantic_encoding_profile=dict(ENCODING_PROFILE),
                           candidate_ids=candidates,pretrim_count=len(candidates))
    return [row for _,row in ranked[:k]]


def evidence(row,match):
    """Use only newly authorized, unchanged source data supplied by the caller."""
    body=row.pop('body');a,b=match['span']
    if b-a>2400:b=a+2400
    if not (0<=a<=b<=len(body)):raise ValueError('Invalid semantic source range')
    row.update(text=body[a:b],body_sha256=hashlib.sha256(body.encode()).hexdigest(),
               evidence_spans=[{'start':a,'end':b,'excerpt_start':0,'excerpt_end':b-a}],
               source_id='team:'+row['space']+':'+row['id'],extraction_policy=POLICY,
               semantic_score=match['semantic_score'],rank=-match['semantic_score'])
    return row

"""Optional verified E5 CPU embeddings. No downloads, credentials or network at inference."""
import asyncio
import hashlib
import json

from . import team_semantic as model

PROVIDER = 'local-e5'
POLICY = 'personal-e5-query-passage-mean-v1'
MAX_CHARS = 60000


def identity():
    return hashlib.sha256(json.dumps([POLICY, model.FILES[model.INFERENCE_FILE][1],
                                      model.FILES['tokenizer.json'][1]]).encode()).hexdigest()


def status():
    ready = model.available()
    return {'provider': PROVIDER, 'model': model.MODEL_ID, 'ready': ready,
            'network_at_inference': False, 'paid_calls': 0, 'max_chars': MAX_CHARS,
            'note': '本地CPU模型已准备，首次使用会加载模型。' if ready else '本地模型或运行依赖尚未准备，可先使用关键词检索。'}


def encode(text, purpose):
    if purpose not in ('query', 'passage') or not text.strip() or len(text) > MAX_CHARS:
        raise ValueError('Unsupported local embedding input')
    if not model.available():
        raise RuntimeError('Local embedding model unavailable')
    encoder = model.encoder()
    # The tokenizer and ONNX session are shared with team retrieval, protected
    # by their reentrant lock. Private text is never sent to a model host.
    with encoder.lock:
        if purpose == 'query':
            vector = encoder.encode(['query: ' + text])[0]
        else:
            _, passages = encoder._prepare({'title': '', 'body': text})
            values = encoder.encode(passages)
            vector = values.mean(axis=0, dtype=encoder.np.float64)
            vector = (vector / max(float(encoder.np.linalg.norm(vector)), 1e-12)).astype(encoder.np.float32)
    return vector.tolist(), len(vector)


async def embed(text, purpose='passage'):
    return await asyncio.to_thread(encode, text, purpose)

"""Frozen-production large-corpus ranking benchmark; no real account writes.

python -m backend.evaluation.ranking_benchmark --help
Steps: prepare (facts/qrels/source freeze), embed (real batch embeddings, resumable),
run (cached vectors + unchanged production functions). Report is a separate command.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import platform
import sqlite3
import subprocess
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from .ranking_dataset import build, corpus, validate
from .ranking_metrics import KS, reciprocal_rank, score


ROOT = Path(__file__).resolve().parents[2]


def digest(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(value).hexdigest()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def source_hashes():
    files = [p for p in (ROOT / 'backend').rglob('*.py')
             if not any(part in ('tests', 'evaluation', '.venv', 'data', '__pycache__') for part in p.relative_to(ROOT).parts)]
    files += [p for p in (ROOT / 'frontend').rglob('*') if p.suffix in ('.js', '.css', '.html')
              and not any(part in ('resume', 'promo', 'node_modules') for part in p.relative_to(ROOT).parts)]
    return {p.relative_to(ROOT).as_posix(): digest(p.read_bytes()) for p in sorted(files)}


def live_embedding_settings(path=None):
    if path:
        paths = [Path(path)]
    else:
        paths = list((Path(os.environ['LOCALAPPDATA']) / 'PersonalMemory/data/profiles').glob('*/settings.json'))
    configs = [json.loads(p.read_text(encoding='utf-8')).get('embedding', {}) for p in paths]
    configs = [c for c in configs if c.get('api_key') and c.get('base_url') and c.get('model')]
    fingerprints = {(c['base_url'], c['model'], c.get('dimension')) for c in configs}
    if len(fingerprints) != 1:
        raise ValueError('Specify --settings: no unique configured embedding provider')
    return configs[0]


def public_embedding(cfg):
    return {key: cfg.get(key) for key in ('base_url', 'model', 'dimension')}


def prepare(out, settings=None):
    bench = build()
    errors = validate(bench)
    if errors:
        raise ValueError(errors)
    out.mkdir(parents=True, exist_ok=True)
    if (out / 'frozen.json').exists():
        old = json.loads((out / 'frozen.json').read_text(encoding='utf-8'))
        if old['source_sha256'] != source_hashes() or old['dataset_sha256'] != digest(bench):
            raise ValueError('Frozen benchmark differs; use a new output directory')
        print('Frozen snapshot already matches.', flush=True)
        return
    save(out / 'dataset.json', bench)
    public = public_embedding(live_embedding_settings(settings))
    frozen = {
        'name': bench['name'], 'frozen_at': datetime.now(timezone.utc).isoformat(),
        'base_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'working_tree_dirty': bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip()),
        'source_sha256': source_hashes(), 'dataset_sha256': digest(bench),
        'generator_sha256': digest(Path(__file__).with_name('ranking_dataset.py').read_bytes()),
        'embedding': public, 'scales': [100, 1000, 5000, 10000], 'noise_arms': ['low', 'high'],
        'configuration': {
            'document_unit': 'Stored MemoryItem, no evaluation rechunking; import/extraction excluded',
            'import_chunk_chars': 2600, 'import_max_chunks': 30,
            'semantic_vector_candidates': 'Exact NumPy cosine; active current vector rows only',
            'semantic_postsort': '0.85*(cosine/max_cosine)+0.15*importance on the requested cosine TopK',
            'importance': 'Unchanged production score_item; no LLM importance judge',
            'learned_reranker': False, 'query_instruction': 'None; same plain text as production embed()',
            'episodic': 'Chinese bigrams/English terms IDF; importance then updated_at tie-break',
            'tool': {'semantic_top_k': 12, 'category_fill': 'Aggregation + category hints only',
                     'page_limit': 100, 'cumulative_sources': 100, 'text_budget_chars': 60000, 'per_item_chars': 6000},
            'legacy': {'top_k': 4, 'broad_top_k': 14, 'category_fill': 'Any category hint',
                       'semantic_chars': 60000, 'episodic_chars': 8000, 'per_item_chars': 6000},
            'no_answer_cutoff': 'No calibrated cosine rejection threshold',
            'MRR': 'Full eligible candidate ordering, separately from truncated MRR@K',
            'timing': 'Local cached-vector calls; one cold norm-cache sample and warm query distributions; excludes network/generation/OS cold start',
            'context': 'Tool first page from fresh task; legacy actual rendered prompt. No autonomous LLM planning and no repeated-page recovery.',
        },
        'environment': {'python': platform.python_version(), 'os': platform.platform(), 'machine': platform.machine()},
        'design': {'queries_per_scale': {'semantic': 400, 'episodic': 200},
                   'positive_per_kind': {'semantic': 40, 'episodic': 20},
                   'negative_per_scale': {'semantic': 80, 'episodic': 40},
                   'noise': 'Low: unrelated daily logs; High: deterministic 70% hard confusion + 30% same low-noise templates',
                   'seed': bench['seed'], 'human_gold_review': 'Not performed; deterministic fact/evidence validation plus agent spot checks',
                   'production_changes': 'Forbidden during this benchmark; hashes verified before and after',
                   'independence': '600 queries reuse 40 semantic anchors/20 episodic topics/preferences; paraphrases are clustered. One corpus seed, not 600 independent intents.'},
    }
    frozen['corpus_sha256'] = {}
    for memory in ('semantic', 'episodic'):
        for noise in ('low', 'high'):
            docs = corpus(bench, memory, 10000, noise)
            with (out / f'documents-{memory}-{noise}.jsonl').open('w', encoding='utf-8') as f:
                for row in docs:
                    f.write(json.dumps(row, ensure_ascii=False) + '\n')
            frozen['corpus_sha256'][f'documents-{memory}-{noise}.jsonl'] = digest((out/f'documents-{memory}-{noise}.jsonl').read_bytes())
    with (out / 'qrels.csv').open('w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerow(['query_id', 'memory', 'document_id', 'grade', 'as_of', 'time_intent'])
        for q in bench['queries']:
            for key, grade in q['grades'].items():
                writer.writerow([q['id'], q['memory'], key, grade, q['as_of'], q['time_intent']])
    save(out / 'frozen.json', frozen)
    print(json.dumps({'prepared': True, 'queries': len(bench['queries']), 'source_files_frozen': len(frozen['source_sha256']),
                      'documents_per_memory_arm': 10000, 'embedding': public}, ensure_ascii=False), flush=True)


def embedding_texts(bench):
    texts = [d['text'] for noise in ('low', 'high') for d in corpus(bench, 'semantic', 10000, noise)]
    texts += [q['query'] for q in bench['queries'] if q['memory'] == 'semantic']
    return list(dict.fromkeys(texts))


def cache_db(out, public):
    db = sqlite3.connect(out / 'embeddings.sqlite3')
    db.execute('CREATE TABLE IF NOT EXISTS vectors (text_sha TEXT PRIMARY KEY, vector BLOB NOT NULL, dimension INTEGER NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS config (id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL)')
    old = db.execute('SELECT fingerprint FROM config WHERE id=1').fetchone()
    fingerprint = digest(public)
    if old and old[0] != fingerprint:
        raise ValueError('Embedding cache provider/model mismatch')
    db.execute('INSERT OR IGNORE INTO config VALUES (1,?)', (fingerprint,)); db.commit()
    return db


async def embed(out, settings=None, batch_size=32, concurrency=4):
    import numpy as np
    bench = json.loads((out / 'dataset.json').read_text(encoding='utf-8'))
    cfg = live_embedding_settings(settings)
    frozen = json.loads((out / 'frozen.json').read_text(encoding='utf-8'))
    if public_embedding(cfg) != frozen['embedding']:
        raise ValueError('Provider/model differs from frozen config')
    db = cache_db(out, public_embedding(cfg))
    texts = embedding_texts(bench)
    known = {row[0] for row in db.execute('SELECT text_sha FROM vectors')}
    pending = [t for t in texts if digest(t.encode()) not in known]
    batches, current, chars = [], [], 0
    for text in pending:
        if current and (len(current) >= batch_size or chars + len(text) > 12000):
            batches.append(current); current, chars = [], 0
        current.append(text); chars += len(text)
    if current: batches.append(current)
    progress_path = out / 'embedding-requests.json'
    history = json.loads(progress_path.read_text(encoding='utf-8')) if progress_path.exists() else []
    print(json.dumps({'unique_texts': len(texts), 'cached': len(known), 'pending': len(pending), 'batches': len(batches)}), flush=True)
    sem = asyncio.Semaphore(concurrency)
    from backend.llm.transport import post_model_json
    completed = 0
    async def worker(batch):
        nonlocal completed
        async with sem:
            start = time.perf_counter()
            for attempt in range(4):
                response = await post_model_json(cfg['base_url'].rstrip('/') + '/embeddings',
                    headers={'authorization': 'Bearer ' + cfg['api_key'], 'content-type': 'application/json'},
                    json={'model': cfg['model'], 'input': batch}, timeout=60)
                if response.status_code != 429 or attempt == 3: break
                await asyncio.sleep(2 ** attempt)
            if response.status_code != 200:
                raise RuntimeError(f'Embedding batch HTTP {response.status_code}; no unsafe automatic replay')
            data = response.json()
            values = sorted(data.get('data', []), key=lambda row: row['index'])
            if len(values) != len(batch): raise ValueError('Incomplete embedding response')
            for text, row in zip(batch, values):
                vector = np.asarray(row['embedding'], dtype=np.float32)
                if vector.ndim != 1 or not np.isfinite(vector).all() or len(vector) != frozen['embedding']['dimension']:
                    raise ValueError('Invalid vector dimension/content')
                db.execute('INSERT OR REPLACE INTO vectors VALUES (?,?,?)', (digest(text.encode()), vector.tobytes(), len(vector)))
            db.commit(); completed += 1
            history.append({'n': len(batch), 'chars': sum(map(len, batch)), 'elapsed_ms': (time.perf_counter()-start)*1000,
                            'usage': data.get('usage', {}), 'completed_at': datetime.now(timezone.utc).isoformat()})
            save(progress_path, history)
            if completed % 20 == 0 or completed == len(batches):
                print(json.dumps({'completed_batches': completed, 'total_batches': len(batches),
                                  'cached_vectors': db.execute('SELECT COUNT(*) FROM vectors').fetchone()[0]}), flush=True)
    try:
        await asyncio.gather(*(worker(batch) for batch in batches))
    finally:
        db.close()


def context_evidence(q, ids, text_by_id):
    available = set(ids)
    groups = q['required_evidence']
    group_recall = sum(bool(set(g) & available) for g in groups) / len(groups) if groups else None
    text = '\n'.join(text_by_id.get(key, '') for key in ids)
    values = q['required_values']
    fact_recall = sum(v in text for v in values) / len(values) if values else None
    return {'evidence_group_recall': group_recall, 'literal_fact_recall': fact_recall,
            'automatic_context_sufficient': bool(group_recall == 1 and fact_recall == 1) if groups else None,
            'human_context_sufficient': None}


async def run(out, *, scales=(100, 1000, 5000, 10000), arms=('low', 'high'), resume=True):
    import numpy as np
    bench = json.loads((out / 'dataset.json').read_text(encoding='utf-8'))
    frozen = json.loads((out / 'frozen.json').read_text(encoding='utf-8'))
    if digest(bench) != frozen['dataset_sha256'] or source_hashes() != frozen['source_sha256']:
        raise ValueError('Frozen dataset/production source changed')
    if digest(Path(__file__).with_name('ranking_dataset.py').read_bytes()) != frozen.get('generator_sha256'):
        raise ValueError('Frozen corpus generator changed')
    if any(digest((out/name).read_bytes()) != value for name,value in frozen['corpus_sha256'].items()):
        raise ValueError('Frozen corpus file changed')
    db = cache_db(out, frozen['embedding'])
    vectors = {key: np.frombuffer(blob, dtype=np.float32).copy() for key, blob in db.execute('SELECT text_sha,vector FROM vectors')}
    db.close()
    missing = [text for text in embedding_texts(bench) if digest(text.encode()) not in vectors]
    if missing: raise ValueError(f'{len(missing)} embedding vectors missing: run embed first')
    # Import only after PM_DATA_DIR/PM_SKILLS_DIR have been isolated by main().
    from backend import conversation_agent as agent
    from backend.llm.client import llm_client
    from backend.memory.semantic import SemanticMemory
    from backend.memory.episodic import EpisodicMemory
    from backend.memory.working import WorkingMemory
    from backend.memory.retriever import Retriever, _detect_hints, _is_aggregation
    from backend.memory.importance import score_item
    from backend.memory.schema import MemoryItem
    from backend.persistence.vector_store import VectorStore
    import backend.memory.semantic as semantic_module

    async def cached_embed(text):
        value = vectors[digest(text.encode())]
        return value.tolist(), len(value)
    async def no_embed(text):
        return None, 0
    cold = []
    timings = []
    for noise in arms:
        for size in scales:
            for memory in ('semantic', 'episodic'):
                target = out / 'runs' / f'{memory}-{noise}-{size}.jsonl'
                if resume and target.exists() and target.with_suffix('.done.json').exists():
                    expected = json.loads(target.with_suffix('.done.json').read_text(encoding='utf-8'))
                    if expected['sha256'] != digest(target.read_bytes()): raise ValueError('Run file changed')
                    print(f'Reusing completed {memory}/{noise}/{size}', flush=True)
                    continue
                print(f'Running {memory}/{noise}/{size}', flush=True)
                docs = corpus(bench, memory, size, noise)
                items = [MemoryItem(memory_type=memory, storage_tier='long' if memory=='semantic' else 'mid', **row) for row in docs]
                for item in items: score_item(item)
                by_id = {item.id: item for item in items}
                text_by_id = {item.id: item.text for item in items}
                selected = [q for q in bench['queries'] if q['memory'] == memory]
                sm, em = SemanticMemory(), EpisodicMemory()
                sm._items = items if memory == 'semantic' else []
                em._items = items if memory == 'episodic' else []
                retriever = Retriever(); retriever.semantic=sm; retriever.episodic=em; retriever.working=WorkingMemory()
                store = VectorStore()
                if memory == 'semantic':
                    store.vectors = np.stack([vectors[digest(item.text.encode())] for item in items])
                    store.index = {'ids': [item.id for item in items], 'count': size, 'dimension': store.vectors.shape[1], 'model': frozen['embedding']['model']}
                    for i, item in enumerate(items): item.vector_id = i
                    start = time.perf_counter()
                    store.search(vectors[digest(selected[0]['query'].encode())].tolist(), top_k=12)
                    cold.append({'memory': memory, 'noise': noise, 'size': size, 'ms': (time.perf_counter()-start)*1000,
                                 'scope': 'First local vector search on a new matrix, includes row-norm cache construction; not OS/network cold start'})
                target.parent.mkdir(parents=True, exist_ok=True)
                rows_count = 0
                with patch.object(llm_client, 'embed', side_effect=cached_embed), patch.object(semantic_module, 'vector_store', store), \
                     patch.object(agent, 'semantic_memory', sm), target.open('w', encoding='utf-8') as f:
                    def emit(q, stage, ids, *, k=None, duration=None, texts=None, details=None, mrr_full=None):
                        nonlocal rows_count
                        row = {'query_id': q['id'], 'memory': memory, 'noise': noise, 'size': size,
                               'kind': q['kind'], 'cluster': q['cluster'], 'stage': stage, 'k': k,
                               'ids': ids, 'duration_ms': duration, 'mrr_full': mrr_full,
                               'metrics': score(ids, q['grades'], k) if k else None,
                               'strict_metrics': score(ids, q['grades'], k, 2) if k else None,
                               'context': context_evidence(q, ids, texts or text_by_id), 'details': details or {}}
                        if k is None:
                            count = len(ids)
                            row['context_recall'] = len(set(ids)&q['grades'].keys())/len(q['grades']) if q['grades'] else None
                            row['context_precision'] = len(set(ids)&q['grades'].keys())/max(1,count) if q['grades'] else None
                        f.write(json.dumps(row, ensure_ascii=False) + '\n'); rows_count += 1
                    for qi, q in enumerate(selected):
                        query = q['query']
                        if memory == 'semantic':
                            # Full cosine ordering, then exact requested-K production calls.
                            full_cosine = store.search(vectors[digest(query.encode())].tolist(), top_k=size,
                                                       allowed_rows={it.vector_id for it in items if not it.metadata.get('merged_into')})
                            cosine_ids = [row[0] for row in full_cosine]
                            all_prod = [it.id for it in await sm.read(query, top_k=size)]
                            all_keyword = [it.id for it in sm._read_keyword(query, top_k=size)]
                            for k in KS:
                                emit(q, 'vector_cosine', cosine_ids[:k], k=k, mrr_full=reciprocal_rank(cosine_ids,q['grades']))
                                start=time.perf_counter(); result=await sm.read(query,top_k=k)
                                elapsed=(time.perf_counter()-start)*1000
                                emit(q, 'production_ranked', [it.id for it in result], k=k, duration=elapsed,
                                     mrr_full=reciprocal_rank(all_prod,q['grades']),
                                     details={'full_rank_first_relevant_strict_rr':reciprocal_rank(all_prod,q['grades'],2)})
                                if k == 5: timings.append({'memory':memory,'noise':noise,'size':size,'stage':'production_ranked','ms':elapsed})
                                emit(q, 'keyword_fallback', all_keyword[:k], k=k, mrr_full=reciprocal_rank(all_keyword,q['grades']))
                            task={'input':{'text':query}, 'sources':{}}
                            start=time.perf_counter(); response=await agent.execute(task,'search_memory',{'query':query})
                            elapsed=(time.perf_counter()-start)*1000
                            page=response['items']; ids=[it['id'] for it in page]
                            details={key:value for key,value in response.items() if key!='items'}
                            details.update({'context_chars':sum(len(it['text']) for it in page),
                                            'shortened_ids':[it['id'] for it in page if it['text']!=text_by_id[it['id']]]})
                            emit(q,'tool_context',ids,texts={it['id']:it['text'] for it in page},duration=elapsed,details=details)
                            for k in KS: emit(q,'tool_context_at_k',ids[:k],k=k)
                            timings.append({'memory':memory,'noise':noise,'size':size,'stage':'tool_context','ms':elapsed})
                        else:
                            start=time.perf_counter(); result=await em.read(query,top_k=size)
                            elapsed=(time.perf_counter()-start)*1000
                            all_episode=[it.id for it in result]
                            for k in KS:
                                emit(q,'production_ranked',all_episode[:k],k=k,mrr_full=reciprocal_rank(all_episode,q['grades']),
                                     details={'full_rank_first_relevant_strict_rr':reciprocal_rank(all_episode,q['grades'],2)})
                            start=time.perf_counter(); await em.read(query,top_k=5)
                            timings.append({'memory':memory,'noise':noise,'size':size,'stage':'production_ranked','ms':(time.perf_counter()-start)*1000})
                        start=time.perf_counter(); recalled=await retriever.recall(query,top_k=4)
                        messages=await retriever.build_messages(query,recalled,broad=_is_aggregation(query),hinted=_detect_hints(query))
                        elapsed=(time.perf_counter()-start)*1000
                        label='S' if memory=='semantic' else 'E'
                        rendered=[line[len(f'- [{label}] '):] for line in messages[0]['content'].splitlines() if line.startswith(f'- [{label}] ')]
                        candidates=recalled[memory]
                        # Parse actual production prompt instead of duplicating its budget loop.
                        ids, rendered_texts = [], {}
                        for line in rendered:
                            exact=[it for it in candidates if line.startswith(it.text)]
                            match=sorted(exact,key=lambda it:-len(it.text))[:1] if exact else [it for it in candidates if line.startswith(it.text[:100])]
                            if len(match)!=1: raise ValueError(f'Ambiguous prompt source mapping for {q["id"]}')
                            item=match[0]; ids.append(item.id); rendered_texts[item.id]=line
                        emit(q,'legacy_prompt',ids,texts=rendered_texts,duration=elapsed,
                             details={'candidate_count':len(candidates),'rendered_count':len(ids),
                                      'prompt_sha256':digest(messages),'prompt_chars':sum(len(m['content']) for m in messages),
                                      'budget_warning':'上下文预算限制' in messages[0]['content'],
                                      'shortened_ids':[key for key in ids if text_by_id[key] not in rendered_texts[key]]})
                        for k in KS: emit(q,'legacy_prompt_at_k',ids[:k],k=k)
                        timings.append({'memory':memory,'noise':noise,'size':size,'stage':'legacy_prompt','ms':elapsed})
                        if (qi+1)%50==0: print(f'  {memory}/{noise}/{size}: {qi+1}/{len(selected)} queries',flush=True)
                save(target.with_suffix('.done.json'),{'rows':rows_count,'queries':len(selected), 'sha256':digest(target.read_bytes()),
                     'size':size,'active_documents':sum(not it.metadata.get('merged_into') for it in items),
                     'difficulty_counts':dict(Counter(it.metadata.get('difficulty','core') for it in items)),
                     'archived_documents':sum(bool(it.metadata.get('merged_into')) for it in items),
                     'text_chars':{'min':min(len(it.text) for it in items),'max':max(len(it.text) for it in items),
                                   'p50':float(np.percentile([len(it.text) for it in items],50)),
                                   'p95':float(np.percentile([len(it.text) for it in items],95))}})
                # Save per-cell timings so interrupted runs can resume without losing provenance.
                save(target.with_suffix('.timings.json'),{'cold':cold[-1:] if memory=='semantic' else [],
                     'samples':[r for r in timings if r['memory']==memory and r['noise']==noise and r['size']==size]})
    unchanged=source_hashes()==frozen['source_sha256']
    save(out/'run-status.json',{'completed_at':datetime.now(timezone.utc).isoformat(),'source_unchanged':unchanged,
         'dataset_unchanged':digest(bench)==frozen['dataset_sha256'],'scales':list(scales),'arms':list(arms)})
    if not unchanged: raise ValueError('Production source changed during evaluation')
    print('All requested cells completed; frozen source unchanged.',flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('prepare','embed','run'))
    p.add_argument('--output',default='build/rag-ranking-evaluation-v2-complete')
    p.add_argument('--settings');p.add_argument('--batch-size',type=int,default=32);p.add_argument('--concurrency',type=int,default=4)
    p.add_argument('--scales',default='100,1000,5000,10000');p.add_argument('--arms',default='low,high');p.add_argument('--no-resume',action='store_true')
    args=p.parse_args();out=Path(args.output).resolve()
    # No application module is imported before isolation, including in the embedding stage.
    with tempfile.TemporaryDirectory(prefix='pm-ranking-eval-') as isolated:
        os.environ['PM_DATA_DIR']=isolated;os.environ['PM_SKILLS_DIR']=str(Path(isolated)/'skills')
        if args.action=='prepare': prepare(out,args.settings)
        elif args.action=='embed': asyncio.run(embed(out,args.settings,args.batch_size,args.concurrency))
        else: asyncio.run(run(out,scales=tuple(map(int,args.scales.split(','))),arms=tuple(args.arms.split(',')),resume=not args.no_resume))


if __name__=='__main__': main()

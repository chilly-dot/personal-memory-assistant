"""Tune only on the independent development split, never on the prospective set."""
import json
import os
import statistics
import tempfile
from .optimization_benchmark import BASE,load,save,sha,documents,vectors_for,check_data
from .ranking_metrics import score


def main():
    with tempfile.TemporaryDirectory(prefix='pm-rag-calibration-') as tmp:
        os.environ['PM_DATA_DIR']=tmp;os.environ['PM_SKILLS_DIR']=tmp+'/skills'
        from backend.memory.retrieval_index import LexicalIndex,eligible,query_scope
        from backend.memory.schema import MemoryItem
        from backend.persistence.vector_store import VectorStore
        check_data();vectors=vectors_for();bench=load(BASE/'development.json');records=[]
        import numpy as np
        for memory in ('semantic','episodic'):
          for arm in ('low','high'):
            items=[MemoryItem(memory_type=memory,storage_tier='long' if memory=='semantic' else 'mid',**r) for r in documents('development',memory,1000,arm)]
            index=LexicalIndex(items);store=VectorStore()
            if memory=='semantic':
                store.vectors=np.stack([vectors[sha(it.text.encode())] for it in items]);store.index={'ids':[it.id for it in items]}
            cache=[]
            for q in bench['queries']:
                if q['memory']!=memory:continue
                scope=query_scope(q['query']);allowed=[i for i,it in enumerate(items) if eligible(it,q['query'],profile=index.profiles[it.id],scope=scope)]
                hits=[(key,s) for key,s,_ in store.search(vectors[sha(q['query'].encode())].tolist(),128,allowed_rows=allowed)] if memory=='semantic' else []
                cache.append((q,hits))
            for coverage in (.08,.10,.14,.18):
              for rescue in ((.70,.78,.85) if memory=='semantic' else (.78,)):
                positives=[];negatives=[];empty=[]
                for q,hits in cache:
                    ids=[it.id for it in index.rank(q['query'],hits,limit=5,min_coverage=coverage,semantic_rescue=rescue)]
                    metrics=score(ids,q['grades'],5)
                    if metrics:positives.append(metrics);empty.append(not ids)
                    else:negatives.append(bool(ids))
                row=dict(memory=memory,noise=arm,coverage=coverage,semantic_rescue=rescue,
                    recall=statistics.mean(r['recall'] for r in positives),ndcg=statistics.mean(r['ndcg'] for r in positives),
                    positive_empty=statistics.mean(empty),negative_nonempty=statistics.mean(negatives))
                row['objective']=row['ndcg']-.5*row['negative_nonempty']-.25*row['positive_empty'];records.append(row)
        candidates=[]
        for coverage in (.08,.10,.14,.18):
          for rescue in (.70,.78,.85):
            selected=[r for r in records if r['coverage']==coverage and (r['memory']=='episodic' or r['semantic_rescue']==rescue)]
            candidates.append(dict(coverage=coverage,semantic_rescue=rescue,objective=statistics.mean(r['objective'] for r in selected)))
        candidates.sort(key=lambda r:(-r['objective'],-r['semantic_rescue'],-r['coverage']))
        result=dict(scope='360 independent development queries,1000 documents,low/high; real embeddings; no prospective/original test ranking inspected',
                    objective='equal mean of four memory/noise cells: NDCG@5 - 0.5*negative_nonempty - 0.25*positive_empty',
                    grid=records,candidates=candidates,selected=candidates[0])
        save(BASE/'development-calibration-final.json',result);print(json.dumps({'selected':candidates[0],'candidates':candidates},ensure_ascii=False))


if __name__=='__main__':main()

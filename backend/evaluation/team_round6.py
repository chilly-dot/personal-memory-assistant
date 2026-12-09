"""Frozen d7ceab1 search, evaluation only."""
from .. import collaboration as teams

def search(space, query, k=5):
    from . import team_round6_retrieval as retrieval
    k = max(1, min(20, int(k)))
    words = retrieval.query_terms(query)
    with teams.transaction() as db:
        s = teams.space_access(db, space)
        rows = []
        if words:
            # Keep raw and normalized queries: normalization can remove a rare
            # bridge term that previously recalled a useful supporting document.
            lanes = list(dict.fromkeys((tuple(teams.tokens(query)[:32]), tuple(words))))
            pool = {}; fusion = {}
            for lane in lanes:
                if not lane: continue
                expression = ' OR '.join('"'+w+'"' for w in lane)
                matches = db.execute('''SELECT d.id,d.space,d.title,d.body,d.version,bm25(document_search,0,0,4,1) AS rank
                    FROM document_search JOIN documents d ON d.id=document_search.id
                    WHERE document_search MATCH ? AND document_search.space=? ORDER BY rank,d.id LIMIT ?''',
                    (expression, space, retrieval.CANDIDATES//len(lanes)))
                for position, match in enumerate(matches):
                    row = dict(match); identity = row['id']
                    pool.setdefault(identity, row)
                    fusion[identity] = fusion.get(identity, 0) + 1/(60+position+1)
            rows = sorted(pool.values(), key=lambda r: (-fusion[r['id']], r['id']))
        rows = retrieval.rerank(rows, words, query, k)
        teams.audit(db, s['org'], 'document.search', space, results=len(rows))
        return rows

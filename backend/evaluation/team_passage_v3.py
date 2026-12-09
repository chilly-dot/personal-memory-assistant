"""Frozen 4b082d6 retrieval, evaluation only; live permissions are still checked."""
import time
from .. import collaboration as teams
from . import team_passage_v3_retrieval as retrieval


def search(space, query, k=5, *, diagnostics=None):
    k=max(1,min(20,int(k)))
    words=retrieval.query_terms(query)
    with teams.transaction() as db:
        s=teams.space_access(db,space)
        start=time.perf_counter()
        rows=retrieval.candidates(db,space,query,words,diagnostics)
        candidate_end=time.perf_counter()
        rows=retrieval.rerank(rows,words,query,k)
        if diagnostics is not None:
            diagnostics.update(candidate_ms=round((candidate_end-start)*1000,3),
                               rerank_excerpt_ms=round((time.perf_counter()-candidate_end)*1000,3))
        teams.audit(db,s['org'],'document.search',space,results=len(rows))
        return rows

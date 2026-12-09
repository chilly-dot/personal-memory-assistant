"""Validate retrieval evidence against fictional source documents, never rankings."""
import hashlib


def verify_result(result, source):
    body=source['body']
    if result['body_sha256']!=hashlib.sha256(body.encode()).hexdigest():
        raise ValueError('Source hash mismatch')
    if result['source_id']!='team:'+result['space']+':'+result['id']:
        raise ValueError('Source identity mismatch')
    pieces=[];previous_end=0;excerpt_offset=0
    for span in result['evidence_spans']:
        start,end=span['start'],span['end']
        if not (isinstance(start,int) and isinstance(end,int) and 0<=start<end<=len(body) and start>=previous_end):
            raise ValueError('Invalid or overlapping source ranges')
        piece=body[start:end];pieces.append(piece);previous_end=end
        if 'text' in span:
            if span['text']!=piece:raise ValueError('Evidence text mismatch')
        else:
            if span['excerpt_start']!=excerpt_offset or span['excerpt_end']!=excerpt_offset+len(piece):
                raise ValueError('Invalid excerpt range mapping')
            if result['text'][span['excerpt_start']:span['excerpt_end']]!=piece:
                raise ValueError('Excerpt slice mismatch')
        excerpt_offset+=len(piece)+3
    if '\n…\n'.join(pieces)!=result['text'] or len(result['text'])>2400:
        raise ValueError('Excerpt reconstruction or budget mismatch')


def audit(traces):
    from .team_dataset import corpus
    cache={};counts={}
    for trace in traces:
        if trace['strategy']=='round5':continue  # Original version has no source offsets.
        key=(trace['scale'],trace['noise'])
        if key not in cache:
            docs,cases=corpus(*key)
            cache[key]=({d['id']:d for d in docs},{q['id']:q for q in cases})
        docs,cases=cache[key]
        if trace['grades']!=cases[trace['id']]['grades']:
            raise ValueError('Question labels differ from frozen source')
        for result in trace['results']:
            verify_result(result,docs[result['logical_id']])
            counts[trace['strategy']]=counts.get(trace['strategy'],0)+1
    return {'passed':True,'verified_results':counts,'scope':'Exact source hashes, IDs, Unicode offsets and excerpt reconstruction; not answer faithfulness.'}

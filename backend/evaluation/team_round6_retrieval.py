"""Frozen d7ceab1 ranking, evaluation only."""
"""Bounded, model-free team retrieval and verifiable original-text excerpts.

Scores are lexical ranking signals, never confidence probabilities. This policy
does not resolve synonyms or infer whether a document answers a question.
"""
import hashlib
import re

POLICY = 'team-lexical-passages-v2'
CANDIDATES = 256
CONTEXT_BUDGET = 2400
STOP = set('请帮 帮我 查询 一下 当前 团队 已有 资料 里面 已经 记录 具体 要求 然后 再帮 核对 信息 详细 基于 请先 有关 是什 什么 哪里 对应 分别 多少 的是 的活 的报 的考 的负 的具 的信 以及'.split())
IDENTIFIER = re.compile(r'(?<![a-z0-9_-])[a-z][a-z0-9]*(?:[-_][a-z0-9]+)+(?![a-z0-9_-])', re.I)


def tokenize(text):
    result = []
    for part in re.findall(r'[a-z0-9_]+|[\u3400-\u9fff]+', text.casefold()):
        result.extend(part[i:i+2] for i in range(max(1,len(part)-1))) if re.match('[\u3400-\u9fff]',part) else result.append(part[:100])
    return list(dict.fromkeys(result))


def query_terms(query):
    codes=identifiers(query)
    # Long conversational lead-ins must not consume the entire term budget.
    if '：' in query and len(query.rsplit('：',1)[0]) > 40:
        query = query.rsplit('：',1)[1]
    query = re.sub(r'分别是什么|是什么|在哪里|由谁|请问|的', ' ', query)
    words = list(dict.fromkeys(tokenize(' '.join(codes))+[w for w in tokenize(query) if w not in STOP]))
    return words if len(words)<=64 else list(dict.fromkeys(words[:32]+words[-32:]))


def identifiers(query):
    return list(dict.fromkeys(m.group().casefold() for m in IDENTIFIER.finditer(query) if any(c.isdigit() for c in m.group())))


def units(body):
    """Sentence ranges use Python Unicode code-point offsets into unmodified text."""
    seen = set()
    for match in re.finditer(r'[^\n。！？!?;；]+[\n。！？!?;；]*', body):
        start,end = match.span()
        for offset in range(start,end,544):
            stop = min(end,offset+640)
            key = ' '.join(body[offset:stop].split())
            if key and key not in seen:
                seen.add(key)
                yield offset,stop
            if stop==end:break


def excerpt(body, words, budget=CONTEXT_BUDGET):
    if not body or budget<=0:return '',[]
    if len(body)<=budget:return body,[{'start':0,'end':len(body),'text':body}]
    candidates=[]
    for start,end in units(body):
        piece=body[start:end].casefold()
        matched={w for w in words if w in piece}
        if matched:candidates.append((start,end,matched))
    selected=[];covered=set();remaining=budget
    while candidates and len(selected)<12:
        best=max(candidates,key=lambda p:(len(p[2]-covered)*2+len(p[2]),-p[0]))
        candidates.remove(best)
        start,end,matched=best
        # Reserve separators too; never exceed the model context limit.
        available=remaining-(3 if selected else 0)
        if available<=0:break
        end=min(end,start+available)
        selected.append((start,end));remaining-=end-start+(3 if len(selected)>1 else 0)
        covered.update(matched)
    if not selected:selected=[(0,min(len(body),budget))]
    merged=[]
    for start,end in sorted(selected):
        if merged and start<=merged[-1][1]:merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
        else:merged.append((start,end))
    spans=[{'start':start,'end':end,'text':body[start:end]} for start,end in merged]
    return '\n…\n'.join(s['text'] for s in spans),spans


def rerank(rows, words, query, k):
    requested=identifiers(query)
    if requested:
        # Explicit codes are constraints, not merely optional OR-search tokens.
        rows=[r for r in rows if set(requested)&set(identifiers(r['title']+'\n'+r['body']))]
    if not rows:return []
    documents=[set(tokenize(r['title']+'\n'+r['body'])) for r in rows]
    # Candidate-only IDF can incorrectly downweight the entity shared by the
    # best matches. Use uniform query coverage; BM25 supplies corpus statistics.
    weights={w:1 for w in words}
    denominator=sum(weights.values()) or 1
    ranked=[]
    for index,(row,terms) in enumerate(zip(rows,documents)):
        coverage=sum(weights[w] for w in words if w in terms)/denominator
        if len(words)>=4 and coverage<.12:continue
        title=set(tokenize(row['title']))
        title_coverage=sum(weights[w] for w in words if w in title)/denominator
        row['lexical_score']=round(coverage+title_coverage+.08/(index+1),6)
        ranked.append((row,terms))
    # Diversify near-duplicate results rather than allowing repeated index pages
    # to occupy every context slot. Preserve numbers and dates in token sets.
    selected=[]
    redundancy={row['id']:0.0 for row,_ in ranked}
    while ranked and len(selected)<k:
        def utility(pair):
            row,terms=pair
            return (row['lexical_score']-.65*redundancy[row['id']],-row['rank'],row['id'])
        best=max(ranked,key=utility);ranked.remove(best)
        selected.append(best[0])
        # Update only against the newly selected document; the maximum against
        # earlier selections is already cached. Same ranking, O(n*k) overlaps.
        chosen=best[1]
        for row,terms in ranked:
            overlap=len(terms&chosen)
            similarity=overlap/max(1,len(terms)+len(chosen)-overlap)
            redundancy[row['id']]=max(redundancy[row['id']],similarity)
    result=[]
    for row in selected:
        body=row.pop('body')
        row['text'],row['evidence_spans']=excerpt(body,words)
        row['body_sha256']=hashlib.sha256(body.encode()).hexdigest()
        row['extraction_policy']=POLICY
        row['source_id']='team:'+row['space']+':'+row['id']
        result.append(row)
    return result

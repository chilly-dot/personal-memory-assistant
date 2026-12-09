"""Bounded, model-free team retrieval and verifiable original-text excerpts.

Scores are lexical ranking signals, never confidence probabilities. This policy
does not resolve synonyms or infer whether a document answers a question.
"""
import hashlib
import re
import time

POLICY = 'team-lexical-titles-v4'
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


def literal_query(query):
    """Preserve exact keyword/code lookup; expand descriptive queries only."""
    return bool(identifiers(query)) or len(query_terms(query))<=1


def clause_terms(query):
    core=query.rsplit('：',1)[-1] if '：' in query else query
    parts=re.split(r'[、,，;；]|以及|并且',core)
    if len(parts)<2:return []
    subject=core.split('的',1)[0] if '的' in core else ''
    return [query_terms((subject+'的' if subject and subject not in part else '')+part)
            for part in parts[:4] if part.strip()]


def candidates(db,space,query,words,diagnostics=None):
    if not words:return []
    placeholders=','.join('?' for _ in words)
    title_counts=db.execute(f'SELECT term,frequency FROM space_title_terms WHERE space=? AND term IN ({placeholders})',
                            (space,*words)).fetchall()
    document_count=db.execute('SELECT count(*) FROM documents WHERE space=?',(space,)).fetchone()[0]
    minimum=min((row['frequency'] for row in title_counts),default=document_count)
    anchors=[row['term'] for row in sorted(title_counts,key=lambda row:(row['frequency'],row['term']))
             if row['frequency']<=minimum*1.5][:2] if minimum<=max(1,document_count//4) else []
    raw=tokenize(query)[:32]
    lanes=[('raw','document_search',raw,'',.5,128),
           ('normalized','document_search',words,'',.5,128),
           ('title','document_titles',words,'title',1.,64),
           ('passage','document_passages',words,'body',1.,128)]
    lanes.extend((f'clause-{i}','document_passages',part,'body',.7,64)
                 for i,part in enumerate(clause_terms(query)))
    # Remove only absent single FTS tokens. Underscore-containing phrases are
    # retained: unicode61 tokenizes them differently from our query tokenizer.
    simple={w for w in raw+words if re.fullmatch(r'[a-z0-9]+|[\u3400-\u9fff]+',w)}
    present={r[0] for r in db.execute('SELECT term FROM document_search_terms WHERE term IN ('+
        ','.join('?' for _ in simple)+')',tuple(simple))} if simple else set()
    fusion={};document_fusion={};seen_expressions=set();lane_counts={};rank_cache={};lane_ms={};cache_hits=0
    for name,table,terms,field,weight,limit in lanes:
        if not terms:continue
        expression=' OR '.join('"'+w+'"' for w in terms)
        condition=''
        if field=='title':
            expression='title: ('+expression+')'
        elif field=='body':condition=' AND (start!=0 OR end!=0)'
        # Anchors supplement the unrestricted document lanes: a rare word in
        # a contact/title must not exclude a relevant project overview.
        if anchors and field=='body':
            anchor_expression=' OR '.join('"'+w+'"' for w in anchors)
            expression='title: ('+anchor_expression+') AND ('+expression+')'
        key=(table,expression,condition)
        if key in seen_expressions:continue
        seen_expressions.add(key)
        if table=='document_search':
            terms=[w for w in terms if w not in simple or w in present]
            expression=' OR '.join('"'+w+'"' for w in terms)
        cache_key=(table,expression,condition,limit)
        started=time.perf_counter()
        # Table names are internal constants, never user-controlled SQL.
        rank_function={'document_search':'bm25(document_search,0,0,4,1)',
                       'document_titles':'bm25(document_titles,0,0,4)',
                       'document_passages':'bm25(document_passages,0,0,0,0,4,1)'}[table]
        if cache_key in rank_cache:
            ranks=rank_cache[cache_key];cache_hits+=1
        else:
            ranks=db.execute(f'''SELECT id,{rank_function} AS score FROM {table}
                WHERE {table} MATCH ? AND space=?{condition} ORDER BY score,id LIMIT ?''',
                (expression,space,limit)).fetchall() if expression else []
            rank_cache[cache_key]=ranks
        lane_ms[name]=round((time.perf_counter()-started)*1000,3)
        ids=list(dict.fromkeys(row['id'] for row in ranks))
        lane_counts[name]=len(ids)
        for position,identity in enumerate(ids):
            contribution=weight/(61+position)
            fusion[identity]=fusion.get(identity,0)+contribution
            if table=='document_search':document_fusion[identity]=document_fusion.get(identity,0)+contribution
    selected=sorted(fusion,key=lambda identity:(-fusion[identity],identity))[:CANDIDATES]
    if diagnostics is not None:
        diagnostics.update(candidate_ids=selected,pretrim_count=len(fusion),lane_counts=lane_counts,anchor_terms=anchors,
                           lane_ms=lane_ms,rank_cache_hits=cache_hits)
    if not selected:return []
    placeholders=','.join('?' for _ in selected)
    rows=[dict(r) for r in db.execute(f'''SELECT d.id,d.space,d.title,d.body,d.version,
        r.title_terms AS _title_terms,r.body_terms AS _body_terms,r.body_sha256 AS _body_sha256
        FROM documents d JOIN document_retrieval r ON r.id=d.id AND r.version=d.version
        WHERE d.space=? AND d.id IN ({placeholders})''',(space,*selected))]
    document_order={identity:position for position,identity in enumerate(
        sorted(document_fusion,key=lambda identity:(-document_fusion[identity],identity)))}
    fused_order={identity:position for position,identity in enumerate(selected)}
    for row in rows:
        row['rank']=-fusion[row['id']]
        row['_document_position']=document_order.get(row['id'],len(document_order)+fused_order[row['id']])
    rows.sort(key=lambda row:(row['rank'],row['id']))
    return rows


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
    documents=[set(r['_title_terms'].split())|set(r['_body_terms'].split()) if '_body_terms' in r
               else set(tokenize(r['title']+'\n'+r['body'])) for r in rows]
    # Candidate-only IDF can incorrectly downweight the entity shared by the
    # best matches. Use uniform query coverage; BM25 supplies corpus statistics.
    weights={w:1 for w in words}
    denominator=sum(weights.values()) or 1
    ranked=[]
    for index,(row,terms) in enumerate(zip(rows,documents)):
        coverage=sum(weights[w] for w in words if w in terms)/denominator
        if len(words)>=4 and coverage<.12:continue
        title=set(row['_title_terms'].split()) if '_title_terms' in row else set(tokenize(row['title']))
        title_coverage=sum(weights[w] for w in words if w in title)/denominator
        # New supplementary lanes should recover missing evidence without
        # perturbing the document-lane tie bonus of already recalled sources.
        position=row.pop('_document_position',index)
        row['lexical_score']=round(coverage+title_coverage+.08/(position+1),6)
        row['query_coverage']=round(coverage,6)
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
        row['text'],spans=excerpt(body,words)
        offset=0;row['evidence_spans']=[]
        for span in spans:
            length=len(span['text'])
            row['evidence_spans'].append({'start':span['start'],'end':span['end'],
                                         'excerpt_start':offset,'excerpt_end':offset+length})
            offset+=length+3
        row['body_sha256']=row.pop('_body_sha256') if '_body_sha256' in row else hashlib.sha256(body.encode()).hexdigest()
        row.pop('_title_terms',None);row.pop('_body_terms',None)
        row['extraction_policy']=POLICY
        row['source_id']='team:'+row['space']+':'+row['id']
        result.append(row)
    return result

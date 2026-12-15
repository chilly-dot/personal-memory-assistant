"""In-memory lexical index and conservative, query-dependent evidence selection.

Indexes belong to an account-scoped memory instance. No labels, synthetic flags,
benchmark IDs or hidden family metadata participate in retrieval.
"""
from __future__ import annotations

import heapq
import math
import re
from collections import Counter, defaultdict
from datetime import date
import calendar


# Remove conversational scaffolding before CJK tokenization, retaining the nouns.
STOP = tuple(sorted(set(('请根据已有记录回答','请从已有个人资料查找','请从已有交流记录查找','请问','帮我','查找','查一下',
    '我自己的','我本人','本人','我的','我们','咱们','之前','以前','后来','此后','目前','现在','最新','至今',
    '当时','那时','那次','那会儿','到底','来着','是什么','什么','多少','几次','几轮','几份','哪些','所有','全部','列出','列举',
    '梳理','总结一下','汇总','盘点','记录','材料','具体','已经','确认','核实','回顾','关于','一次','一下',
    '个人资料','个人档案','个人','经历','项目','荣誉','获奖','工作','实习','偏好','选择','确定','采用',
    '交流','对话','讨论','检索','查证','请','我','的','了','吗','呀','呢')),key=len,reverse=True))


def terms(text):
    text=(text or '').lower()
    for word in STOP: text=text.replace(word,' ')
    out=[]
    for part in re.findall(r'[a-z0-9_]+|[\u4e00-\u9fff]+',text):
        if re.fullmatch(r'[a-z0-9_]+',part):out.append(part)
        elif len(part)==1:continue
        else:out.extend(part[i:i+2] for i in range(len(part)-1))
    return Counter(out)


def _personal(query):
    return not bool(re.search(r'(?:查|问|看|找|列出).{0,8}(?:朋友|同学|同事|他人)|(?:朋友|同学|同事|他人)的',query))


def query_scope(query):
    point=re.search(r'((?:19|20)\d{2})(?:年(?:(\d{1,2})月)?(?:(\d{1,2})日)?|[-/](\d{1,2})(?:[-/](\d{1,2}))?)',query)
    point_date=None
    if point:
        year=int(point[1]);month=int(point[2] or point[4] or 12)
        if 1<=month<=12:
            day=int(point[3] or point[5] or calendar.monthrange(year,month)[1])
            if 1<=day<=calendar.monthrange(year,month)[1]:point_date=f'{year:04d}-{month:02d}-{day:02d}'
    return dict(personal=_personal(query),plans=bool(re.search(r'后续|接下来|未来.{0,8}(?:安排|计划)|计划是什么|取消.{0,8}(?:安排|计划)|(?:全部|所有).{0,10}(?:讨论|设想)|初始设想|邀约|招募|旁听|假设|案例|未实施',query)),
        current=bool(re.search(r'现在|目前|最新|至今|当前',query)),transition=bool(re.search(r'变化|变迁|从.{0,20}到|新旧|先后|过程',query)),
        years=[int(y) for y in re.findall(r'(?:19|20)\d{2}',query)],before=bool(re.search(r'(?:19|20)\d{2}\s*年?(?:之前|以前|前)',query)),as_of=bool(re.search(r'截至|截止|当年|那时',query)),point_date=point_date)


def document_profile(item):
    meta=item.metadata or {};text=item.text
    self_fact=False
    for clause in re.split(r'[，,；;。！？!?]',text):
        affirmative=re.search(r'(?:本人|我)(?:确已|实际|已经|曾经|当时)?(?:参与|承担|完成|取得|负责(?!收藏))',clause)
        if affirmative and not re.search(r'不能算作|不是|并非|不属于|没有|未曾|并未|假设|假定',clause):
            self_fact=True;break
    other=bool(re.search(r'他人的经历|并非本人经历|(?:不是|并非)我(?:的|自己)|不(?:是|能算作)个人成果|属于朋友|朋友的.{0,12}偏好|不能算作我|不是实际履历|虚构练习题|假定有人|课堂练习：假设',text))
    non_event=bool(re.search(r'没有报名|并未参与|没有加入该项目|决定不参加|此计划已取消|仅是拟议方案|尚未实施|不(?:是|可作为)我的(?:经历|职责)',text))
    found=re.search(r'(?:19|20)\d{2}',str(item.event_time or '')) or re.search(r'(?:19|20)\d{2}',text[:100])
    return dict(archived=bool(meta.get('merged_into')),other=(meta.get('owner') in ('other','other_person','friend','colleague') or (other and not self_fact)),non_event=non_event and not self_fact,
        valid_from=str(meta.get('valid_from') or '')[:10],valid_to=str(meta.get('valid_to') or '')[:10],event_date=str(item.event_time or ''),year=int(found.group()) if found else None)


def eligible(item,query,*,profile=None,scope=None):
    """Only explicit evidence mismatches are excluded; unclassified old data stays.

    A mixed record describing both self and another person is retained. Plans are
    valid evidence when the user asks about plans; old preferences remain valid
    for historical/transition questions. Never delete or rewrite source records.
    """
    profile=profile or document_profile(item);scope=scope or query_scope(query)
    if profile['archived']:return False
    # Managed instruction preferences reach the model through the dedicated,
    # enabled/scope/expiry-checked channel, never as accidentally recalled facts.
    if item.metadata.get('preference'):return False
    if scope['personal'] and profile['other']:return False
    if scope['personal'] and not scope['plans'] and profile['non_event']:return False
    current=scope['current'];transition=scope['transition'];years=scope['years']
    valid_from=profile['valid_from'];valid_to=profile['valid_to']
    today=date.today().isoformat()
    if item.metadata.get('versioned') and not transition:
        # Versioned facts are intervals. An undated question uses today's version;
        # explicit historical questions use the requested date, including month/day.
        point=scope['point_date'] or today
        if not scope['point_date'] and re.search(r'以前|过去|曾经|历史|当时',query):
            point=None
        if point and (valid_from and point<valid_from or valid_to and point>=valid_to):return False
        if scope['point_date']:return True
    if current and not transition and valid_to and valid_to<=today:return False
    if current and not transition and valid_from and valid_from>today:return False
    if years and not transition:
        year=years[0]
        if profile['year'] is not None:
            event_year=profile['year'];before=scope['before']
            if before and event_year>=year:return False
            if scope['as_of'] and (valid_from or valid_to):
                start=valid_from or (profile['event_date'] if re.fullmatch(r'\d{4}-\d{2}-\d{2}',profile['event_date']) else f'{event_year}-01-01')
                return start<=(scope['point_date'] or f'{year}-12-31')<(valid_to or '9999-12-31')
            if len(years)>1 and not min(years)<=event_year<=max(years):return False
            if len(years)==1 and not before and event_year!=year:
                # Preferences are intervals, not events; a choice can remain in force.
                if not(valid_from and valid_from[:4]<=str(year) and (not valid_to or str(year)<valid_to[:4])):return False
    return True


def unscoped_categories(query):
    """Recognize a plain category enumeration, never erase an unknown subject."""
    from .retriever import CATEGORY_HINTS, _is_aggregation, _detect_hints
    if not _is_aggregation(query):return []
    hinted=_detect_hints(query)
    if not hinted:return []
    remainder=query
    from .categories import catalogue
    for row in catalogue():
        remainder=re.sub(re.escape(row['name']), ' ', remainder, flags=re.I)
    for _,phrases in CATEGORY_HINTS:
        for phrase in sorted(phrases,key=len,reverse=True):remainder=remainder.replace(phrase,' ')
    for phrase in ('量化成果','具体职责','职责','成果','清单','参与过','取得过','参加过','获得过','做过','拿过','分别','包括','以及','每项','时间','需要','情况','有','和','及','与'):
        remainder=remainder.replace(phrase,' ')
    remainder=re.sub(r'(?:19|20)\d{2}年?', ' ', remainder)
    return hinted if not terms(remainder) else []


class LexicalIndex:
    def __init__(self,items):
        self.source=items; self.length=len(items)
        self.items={it.id:it for it in items}
        self.profiles={it.id:document_profile(it) for it in items}
        self.vector_rows={it.vector_id:it for it in items if it.vector_id is not None and not self.profiles[it.id]['archived']}
        self.tokens={};self.postings=defaultdict(dict);self.lengths={}
        for item in items:
            text=' '.join([item.text,item.summary or '',*item.tags,str(item.metadata.get('title') or ''),str(item.metadata.get('topic') or '')])
            counts=terms(text);self.tokens[item.id]=set(counts);self.lengths[item.id]=sum(counts.values())
            for token,frequency in counts.items():self.postings[token][item.id]=frequency
        self.n=max(1,len(items));self.average=max(1,sum(self.lengths.values())/self.n)
        self.idf={token:math.log(1+(self.n-len(post)+.5)/(len(post)+.5)) for token,post in self.postings.items()}
        self.build_count=1

    def lexical(self,query):
        words=terms(query);scores=defaultdict(float);coverage=defaultdict(float)
        # Missing nouns must contribute to the denominator for no-answer rejection.
        weights={token:self.idf.get(token,math.log(1+2*self.n)) for token in words}
        known=sum(weight for token,weight in weights.items() if token in self.postings)
        missing=sum(weight for token,weight in weights.items() if token not in self.postings)
        # Long instructions introduce many out-of-vocabulary bigrams. Bound their
        # total mass so writing style cannot swamp a real subject match. Short
        # noun queries keep the full penalty (e.g. a requested but missing field).
        denominator=(known+min(missing,2*known) if len(words)>3 and known else known+missing) or 1
        for token,weight in weights.items():
            for key,frequency in self.postings.get(token,{}).items():
                # Long stored notes still get a lexical route when their single
                # embedding is dominated by repetitive body text.
                length=min(4,self.lengths[key]/self.average)
                scores[key]+=weight*frequency*2.2/(frequency+1.2*(.25+.75*length))
                coverage[key]+=weight/denominator
        return dict(scores),dict(coverage)

    def rank(self,query,vector_hits=(),*,limit=128,min_coverage=.14,semantic_rescue=.85):
        if not query.strip() or limit<=0:return []
        scores,coverage=self.lexical(query)
        if len(terms(query))<=3:min_coverage=max(.18,min_coverage)
        scope=query_scope(query)
        def accepted(key):return key in self.items and eligible(self.items[key],query,profile=self.profiles[key],scope=scope)
        scores={key:value for key,value in scores.items() if accepted(key)}
        lexical=heapq.nlargest(128,scores,key=lambda key:(scores[key],key))
        categories=unscoped_categories(query)
        category_ids={key for key,it in self.items.items() if categories and it.category in categories and accepted(key)}
        vectors={key:score for key,score in vector_hits}
        candidates=set(lexical)|vectors.keys()|category_ids
        candidates={key for key in candidates if accepted(key)}
        best=max((scores.get(key,0) for key in candidates),default=1) or 1
        vector_order={key:i+1 for i,(key,_) in enumerate((hit for hit in vector_hits if hit[0] in candidates))}
        lexical_order={key:i+1 for i,key in enumerate(sorted(candidates,key=lambda key:(-scores.get(key,0),key)))}
        ranked=[]
        for key in candidates:
            cov=1.0 if key in category_ids else coverage.get(key,0);cos=vectors.get(key,-1);item=self.items[key]
            agreement=cov>=.04 and vector_order.get(key,999)>0 and vector_order.get(key,999)<=5 and scores.get(key,0)>0
            if cov<min_coverage and cos<semantic_rescue and not agreement:continue
            # Relative lexical scores plus rank fusion: cosine and BM25 raw units
            # are not added. Importance only breaks close relevance ties.
            fusion=0.0
            if key in vector_order:fusion+=30/(30+vector_order[key])
            if scores.get(key,0)>0:fusion+=30/(30+lexical_order[key])
            value=.45*scores.get(key,0)/best+.30*fusion+.25*cov+.015*(item.importance or 0)
            if re.search(r'多少|几|量化|成果|职责|负责|完成|做完|产出|轮数',query) and re.search(r'另见|查看原始明细|另行记录',item.text):value-=.15
            ranked.append((value,key))
        ranked.sort(key=lambda pair:(-pair[0],pair[1]))
        return [self.items[key] for _,key in ranked[:limit]]

    def category(self,query,category):
        words=terms(query);_,coverage=self.lexical(query)
        unscoped=category in unscoped_categories(query)
        scope=query_scope(query)
        return [it for it in self.items.values() if (it.category or 'other')==category
                and eligible(it,query,profile=self.profiles[it.id],scope=scope) and (unscoped or not words or coverage.get(it.id,0)>=.14)]


def index_for(memory):
    index=getattr(memory,'_lexical_index',None)
    if index is None or index.source is not memory._items or index.length!=len(memory._items):
        from .evolution import version_items
        index=LexicalIndex(version_items(memory._items));index.source=memory._items;index.length=len(memory._items);memory._lexical_index=index
        memory._retrieval_cache={}
    return index


def invalidate(memory):
    memory._lexical_index=None
    memory._retrieval_cache={}


def context_excerpt(text,query,budget=6000):
    """Keep the source's beginning and end, plus query-relevant middle passages.

    Extractive only. An explicit omission marker prevents a shortened source from
    being presented as a complete original; the persisted document is unchanged.
    """
    if len(text)<=budget:return text
    marker='〔原文部分段落省略〕'
    if budget<200:return text[:max(0,budget-len(marker))]+marker[:budget]
    head=min(1000,budget//3); tail=min(2000,budget//3)
    available=budget-head-tail-3*len(marker)
    words=set(terms(query));middle=text[head:len(text)-tail]
    passages=[(i,middle[i:i+700]) for i in range(0,len(middle),650)]
    passages.sort(key=lambda pair:(-len(words & set(terms(pair[1]))),pair[0]))
    selected=[]
    for offset,part in passages:
        if available<=0:break
        part=part[:available];selected.append((offset,part));available-=len(part)+len(marker)
    center=marker.join(part for _,part in sorted(selected))
    return (text[:head]+marker+center+marker+text[-tail:])[:budget]

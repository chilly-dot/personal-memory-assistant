"""Export the frozen large-scale RAG ranking results, without invented total scores."""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import shutil
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from .ranking_benchmark import digest, save, source_hashes
from .ranking_metrics import bootstrap, need_group


FIELDS = ('precision', 'recall', 'hit', 'mrr_at_k', 'ndcg', 'precision_ceiling', 'precision_ceiling_attainment')
STAGES = {'vector_cosine':'原始向量排序','production_ranked':'生产检索排序','keyword_fallback':'关键词降级排序',
          'tool_context_at_k':'工具首轮上下文前K条','legacy_prompt_at_k':'传统问答提示词前K条',
          'tool_context':'工具首轮完整上下文','legacy_prompt':'传统问答完整提示词'}
KINDS = {'exact':'精确事实','paraphrase':'同义改写','colloquial':'口语表达','typo':'错别字',
         'long':'长问题','multi_condition':'多事实与条件','aggregate':'完整列举','temporal':'时间与版本','unanswerable':'无答案'}


def write_csv(path, rows):
    if not rows: return
    fields=list(dict.fromkeys(key for row in rows for key in row))
    with Path(path).open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        for row in rows:
            writer.writerow({key:json.dumps(value,ensure_ascii=False) if isinstance(value,(dict,list)) else value for key,value in row.items()})


def distribution(values):
    import numpy as np
    return {'n':len(values),'mean':statistics.mean(values),'p50':float(np.percentile(values,50)),
            'p95':float(np.percentile(values,95)),'max':max(values)} if values else None


def assemble(source, dest):
    frozen=json.loads((source/'frozen.json').read_text(encoding='utf-8'))
    status=json.loads((source/'run-status.json').read_text(encoding='utf-8'))
    bench=json.loads((source/'dataset.json').read_text(encoding='utf-8'))
    if not status['source_unchanged'] or source_hashes()!=frozen['source_sha256']:
        raise ValueError('Frozen production no longer matches')
    queries={q['id']:q for q in bench['queries']}
    expected={f'{memory}-{noise}-{size}' for memory in ('semantic','episodic') for noise in ('low','high') for size in (100,1000,5000,10000)}
    actual={p.name.removesuffix('.done.json') for p in (source/'runs').glob('*.done.json')}
    if actual!=expected or len(queries)!=600:raise ValueError('Full16-cell /600-query benchmark is incomplete')
    groups=defaultdict(list);by_kind=defaultdict(list);by_need=defaultdict(list);by_domain=defaultdict(list);by_time=defaultdict(list)
    contexts=defaultdict(list);negative=defaultdict(list);timings=defaultdict(list)
    metadata=[];examples=[];raw_hashes={};case_summary=[];metric_rows=[]
    dest.mkdir(parents=True,exist_ok=True)
    archive=dest/'raw';archive.mkdir(exist_ok=True)
    semantic_docs={row['id']:row for row in bench['semantic_core']}
    for path in sorted((source/'runs').glob('*.jsonl')):
        done=json.loads(path.with_suffix('.done.json').read_text(encoding='utf-8'))
        raw_hashes[path.name]=digest(path.read_bytes())
        if raw_hashes[path.name]!=done['sha256']:raise ValueError('Raw hash mismatch')
        memory,noise,size=path.stem.split('-');size=int(size)
        from .ranking_dataset import corpus
        corpus_rows=corpus(bench,memory,size,noise)
        metadata.append({'memory':memory,'noise':noise,'size':size,**done,
                         'retrieval_eligible_documents':done['active_documents'] if memory=='semantic' else size,
                         'category_counts':dict(Counter(r['category'] for r in corpus_rows)),
                         'owner_counts':dict(Counter(r['metadata'].get('owner','self') for r in corpus_rows)),
                         'year_counts':dict(Counter(r['event_time'][:4] for r in corpus_rows))})
        with path.open(encoding='utf-8') as f:
            count=0
            for line in f:
                row=json.loads(line);count+=1;q=queries[row['query_id']]
                base=(memory,noise,size,row['stage'],row['k'])
                if row['k'] is not None:
                    if row['metrics']:
                        for mode,field in [('standard','metrics'),('strict','strict_metrics')]:
                            scored={'cluster':q['cluster'],'query_id':q['id'],**row[field]}
                            if row['mrr_full'] is not None:
                                scored['mrr_full']=row['mrr_full'] if mode=='standard' else row['details'].get('full_rank_first_relevant_strict_rr')
                            groups[base+(mode,)].append(scored)
                            by_kind[base+(mode,q['kind'])].append(scored)
                            by_need[base+(mode,need_group(scored['gold_count']))].append(scored)
                            by_time[base+(mode,q['time_intent'])].append(scored)
                            if memory=='semantic':
                                domains=sorted({semantic_docs[key]['category'] for key in q['grades']})
                                by_domain[base+(mode,'+'.join(domains))].append(scored)
                        metric_rows.append({'query_id':q['id'],'memory':memory,'noise':noise,'size':size,
                            'kind':q['kind'],'stage':row['stage'],'k':row['k'],**row['metrics'],
                            'mrr_full':row['mrr_full'],'strict_recall':row['strict_metrics']['recall'],
                            'strict_hit':row['strict_metrics']['hit'],'strict_ndcg':row['strict_metrics']['ndcg'],
                            'ids':row['ids']})
                    else:
                        negative[base].append({'query_id':q['id'],'cluster':q['cluster'],
                                               'nonempty':float(bool(row['ids'])),'returned':len(row['ids'])})
                        metric_rows.append({'query_id':q['id'],'memory':memory,'noise':noise,'size':size,
                            'kind':q['kind'],'stage':row['stage'],'k':row['k'],
                            **{field:None for field in FIELDS},'gold_count':0,'hits':None,'mrr_full':None,
                            'strict_recall':None,'strict_hit':None,'strict_ndcg':None,
                            'unanswerable_nonempty':bool(row['ids']),'returned_count':len(row['ids']),'ids':row['ids']})
                else:
                    contexts[base[:4]].append(row)
                    case_summary.append({'query_id':q['id'],'memory':memory,'noise':noise,'size':size,
                         'kind':q['kind'],'stage':row['stage'],'query':q['query'],'gold_count':len(q['grades']),
                         'returned_count':len(row['ids']),'context_recall':row['context_recall'],
                         'context_precision':row['context_precision'],**row['context'],
                         'human_label_review':None,'details':row['details'],'ids':row['ids']})
                    if row['context']['automatic_context_sufficient'] is False or (not q['grades'] and row['ids']):
                        examples.append({'memory':memory,'noise':noise,'size':size,'stage':row['stage'],
                                         'query_id':q['id'],'query':q['query'],'kind':q['kind'],
                                         'gold':q['grades'],'returned':row['ids'],'evidence':row['context'],
                                         'details':row['details']})
        if count!=done['rows']:raise ValueError('Raw row count mismatch')
        with path.open('rb') as src,gzip.open(archive/(path.name+'.gz'),'wb') as dst:
            shutil.copyfileobj(src,dst)
        cell=json.loads(path.with_suffix('.timings.json').read_text(encoding='utf-8'))
        for sample in cell['samples']:
            timings[(memory,noise,size,sample['stage'])].append(sample['ms'])
    overall=[];kinds=[];needs=[];paired=[];domains=[];time_intents=[]
    for key,rows in groups.items():
        memory,noise,size,stage,k,mode=key
        fields=list(FIELDS)
        if all(r.get('mrr_full') is not None for r in rows): fields+=['mrr_full']
        overall.append({'memory':memory,'noise':noise,'size':size,'stage':stage,'k':k,'mode':mode,
                        'n':len(rows),'clusters':len({r['cluster'] for r in rows}),
                        **{f:statistics.mean(r[f] for r in rows) for f in fields},
                        'ci95':bootstrap(rows,fields)})
    for grouping,output,name in [(by_kind,kinds,'kind'),(by_need,needs,'need'),(by_domain,domains,'domain'),(by_time,time_intents,'time_intent')]:
        for key,rows in grouping.items():
            memory,noise,size,stage,k,mode,label=key
            fields=list(FIELDS)
            if all(r.get('mrr_full') is not None for r in rows):fields+=['mrr_full']
            output.append({'memory':memory,'noise':noise,'size':size,'stage':stage,'k':k,'mode':mode,
                           name:label,'n':len(rows),'clusters':len({r['cluster'] for r in rows}),
                           **{f:statistics.mean(r[f] for r in rows) for f in fields}})
    for key,rows in groups.items():
        memory,noise,size,stage,k,mode=key
        comparisons=[]
        if noise=='high':comparisons.append(('high_minus_low',(memory,'low',size,stage,k,mode)))
        if size==10000:comparisons.append(('10000_minus_100',(memory,noise,100,stage,k,mode)))
        for name,reference_key in comparisons:
            reference={r['query_id']:r for r in groups[reference_key]}
            deltas=[{'cluster':r['cluster'],**{f:r[f]-reference[r['query_id']][f] for f in FIELDS}} for r in rows]
            paired.append({'memory':memory,'noise':noise,'size':size,'stage':stage,'k':k,'mode':mode,'comparison':name,
                           'n':len(deltas),**{f:statistics.mean(r[f] for r in deltas) for f in FIELDS},
                           'ci95':bootstrap(deltas,list(FIELDS))})
    context_rows=[]
    for key,rows in contexts.items():
        memory,noise,size,stage=key
        positive=[r for r in rows if r['context_recall'] is not None]
        negative_rows=[r for r in rows if r['context_recall'] is None]
        context_rows.append({'memory':memory,'noise':noise,'size':size,'stage':stage,
            'positive_n':len(positive),'negative_n':len(negative_rows),
            'recall':statistics.mean(r['context_recall'] for r in positive),
            'precision':statistics.mean(r['context_precision'] for r in positive),
            'evidence_group_recall':statistics.mean(r['context']['evidence_group_recall'] for r in positive),
            'literal_fact_recall':statistics.mean(r['context']['literal_fact_recall'] for r in positive),
            'automatic_sufficiency':statistics.mean(r['context']['automatic_context_sufficient'] for r in positive),
            'negative_nonempty_rate':statistics.mean(bool(r['ids']) for r in negative_rows),
            'mean_returned':statistics.mean(len(r['ids']) for r in rows),
            'shortened_queries':sum(bool(r['details']['shortened_ids']) for r in rows),
            'budget_warning_queries':sum(r['details'].get('budget_warning',False) for r in rows),
            'has_more_queries':sum(r['details'].get('has_more',False) for r in rows),
            'source_budget_exhausted_queries':sum(r['details'].get('source_budget_exhausted',False) for r in rows)})
    negative_rows=[]
    for key,rows in negative.items():
        memory,noise,size,stage,k=key
        negative_rows.append({'memory':memory,'noise':noise,'size':size,'stage':stage,'k':k,'n':len(rows),
            'nonempty_rate':statistics.mean(r['nonempty'] for r in rows),'mean_returned':statistics.mean(r['returned'] for r in rows),
            'clusters':len({r['cluster'] for r in rows}),
            'ci95':bootstrap(rows,['nonempty'])['nonempty']})
    timing_rows=[{'memory':key[0],'noise':key[1],'size':key[2],'stage':key[3],**distribution(values)} for key,values in timings.items()]
    cold=[row for path in (source/'runs').glob('*.timings.json') for row in json.loads(path.read_text(encoding='utf-8'))['cold']]
    requests=json.loads((source/'embedding-requests.json').read_text(encoding='utf-8'))
    corpus_checks={}
    from .ranking_dataset import corpus
    for memory in ('semantic','episodic'):
        for noise in ('low','high'):
            path=source/f'documents-{memory}-{noise}.jsonl'
            actual=[json.loads(line) for line in path.open(encoding='utf-8')]
            corpus_checks[path.name]={'file_hash_matches_frozen':digest(path.read_bytes())==frozen['corpus_sha256'][path.name],
                                     'generator_reproduces_exact_records':actual==corpus(bench,memory,10000,noise)}
    if not all(all(row.values()) for row in corpus_checks.values()):raise ValueError('Frozen corpus cannot be reproduced')
    sensitivity=json.loads((source/'embedding-sensitivity.json').read_text(encoding='utf-8'))
    drift=json.loads((source/'single-input-drift.json').read_text(encoding='utf-8'))
    import sqlite3
    from .ranking_benchmark import embedding_texts
    wanted={digest(text.encode()) for text in embedding_texts(bench)}
    used_hash=hashlib.sha256();used_count=0
    with sqlite3.connect(source/'embeddings.sqlite3') as db:
        for key,vector in db.execute('SELECT text_sha,vector FROM vectors ORDER BY text_sha'):
            if key in wanted:used_hash.update(key.encode());used_hash.update(vector);used_count+=1
    if used_count!=len(wanted):raise ValueError('Used embedding cache incomplete')
    payload={'schema_version':2,'frozen':frozen,'run_status':status,'dataset_policies':bench['policies'],
             'dataset_revision':bench['revision'],'preflight_corrections':bench['preflight_corrections'],
             'queries':len(queries),'query_counts':dict(Counter(q['memory'] for q in queries.values())),
             'query_scale_arm_instances':4800,'overall':overall,'by_kind':kinds,'by_need':needs,
             'contexts':context_rows,'negatives':negative_rows,'latency':timing_rows,'cold_norm_cache':cold,'paired_deltas':paired,
             'corpus_integrity':corpus_checks,
             'used_embedding_cache':{'vectors':used_count,'sha256_text_sorted_vectors':used_hash.hexdigest(),
                                     'model':frozen['embedding'],'dtype':'float32','query_encoding':'batch cached, no instruction'},
             'evaluation_source_sha256':{p.name:digest(p.read_bytes()) for p in Path(__file__).parent.glob('ranking_*') if p.is_file()},
             'corpora':metadata,'by_domain':domains,'by_time_intent':time_intents,
             'single_batch_validation':json.loads((source/'single-batch-validation.json').read_text(encoding='utf-8')),
             'embedding_sensitivity':{'summary':sensitivity['summary'],'scope':sensitivity['scope'],
                                      'drift_samples':len(drift['comparisons']),
                                      'min_cosine':min(r['cosine'] for r in drift['comparisons']),
                                      'max_abs_delta':max(r['max_abs_delta'] for r in drift['comparisons']),
                                      'same_format_repeats':drift['repeats']},
             'raw_sha256':raw_hashes,'embedding_requests':{
                 'batches':len(requests),'texts':sum(r['n'] for r in requests),
                 'scope':'Cache-building history includes preflight corpus revisions; six single/batch consistency probes are recorded separately.',
                 'tokens':sum(r['usage'].get('total_tokens',0) for r in requests),
                 'latency_ms':distribution([r['elapsed_ms'] for r in requests])},
             'labels':{'stages':STAGES,'kinds':KINDS},
             'limitations':[
                 '采用受控模板合成资料，没有真实用户流量和独立人工相关性标签；不证明真实场景泛化效果。测试集未参与生产调参，但经历过评测设计预跑修订，并非第三方盲测。',
                 '多道变体复用有限事实锚点；区间按变体族聚类，只描述本基准；聚合题重叠和单个语料种子仍带来依赖。',
                 '历史对话每格每类20道正例，仍应增加独立主题，不能通过合并8个规模/干扰组合假装样本增多。',
                 '所有核心答案在每个规模下均存在，新增资料按构造均为干扰；本轮隔离干扰增长，不模拟正确事实数量增长。',
                 '高干扰组为70%构造混淆项和30%低相似资料，并非另一批独立抽样语料；低干扰模板重复度较高。',
                 '主基线向量由批量编码构建，6项严格批量/逐条数值检查未通过；196段文本、96题的敏感性对照量化部分影响，未将全部万条噪声资料逐条重建。',
                 '历史对话中的归档副本是额外鲁棒性压力条件；正常历史对话写入流程并无内置归档生命周期。',
                 'MRR(full)与MRR@K不同；生产重要度重排受候选池K影响，因此各K独立调用，不由一份Top50截断代替。',
                 '上下文足以回答采用确定的正确证据和字段字符串核对，不是人工评估、Faithfulness、回答正确率或生成质量。',
                 '工具上下文仅测新任务首次返回，不测模型自主规划、后续翻页、跨轮来源累积或最终回答。',
                 '传统提示词路径测试时将另一类记忆置空，以分离归因；没有测正常三层记忆同时竞争的效果。',
                 '本地耗时不含嵌入网络和回答生成；冷样本仅指范数缓存冷，不是操作系统/磁盘冷启动，也没有并发服务压测。',
                 '本轮没有修改生产检索逻辑，也没有重建安装包。'],
             'sources':[{'title':'Stanford Introduction to Information Retrieval: ranked retrieval evaluation',
                         'url':'https://nlp.stanford.edu/IR-book/html/htmledition/evaluation-of-ranked-retrieval-results-1.html'},
                        {'title':'Sentence Transformers InformationRetrievalEvaluator documentation',
                         'url':'https://www.sbert.net/docs/package_reference/sentence_transformer/evaluation.html'}]}
    save(dest/'ranking-results.json',payload)
    save(dest/'frozen-baseline.json',frozen)
    save(dest/'embedding-sensitivity.json',sensitivity)
    save(dest/'single-input-drift.json',drift)
    save(dest/'single-batch-validation.json',payload['single_batch_validation'])
    write_csv(dest/'embedding-sensitivity.csv',sensitivity['summary'])
    for table,rows in [('overall',overall),('by-kind',kinds),('by-required-count',needs),('by-domain',domains),('by-time-intent',time_intents),('contexts',context_rows),
                       ('negatives',negative_rows),('latency',timing_rows),('corpora',metadata),('paired-deltas',paired),('query-metrics-all-k',metric_rows),
                       ('query-context-review',case_summary)]:
        write_csv(dest/(table+'.csv'),rows)
    write_csv(dest/'queries.csv',list(queries.values()))
    shutil.copyfile(source/'qrels.csv',dest/'qrels.csv')
    for name in ('dataset.json','documents-semantic-low.jsonl','documents-semantic-high.jsonl',
                 'documents-episodic-low.jsonl','documents-episodic-high.jsonl'):
        with (source/name).open('rb') as src,gzip.open(archive/(name+'.gz'),'wb') as dst:shutil.copyfileobj(src,dst)
    # Representative failures, sampled deterministically across stage/scale/kind.
    example_groups=defaultdict(list)
    for row in examples:example_groups[(row['memory'],row['noise'],row['size'],row['stage'],row['kind'])].append(row)
    examples=[rows[0] for rows in example_groups.values()]
    save(dest/'failure-examples.json',examples)
    template=Path(__file__).with_name('ranking_dashboard.html').read_text(encoding='utf-8')
    dashboard_data={key:payload[key] for key in ('queries','query_scale_arm_instances','overall','by_kind','by_need','contexts','negatives','latency','labels','limitations','embedding_sensitivity','corpora')}
    dashboard_data['failures']=examples
    (dest/'dashboard.html').write_text(template.replace('__RANKING_DATA__',json.dumps(dashboard_data,ensure_ascii=False).replace('</','<\\/')),encoding='utf-8')
    (dest.parent.parent/'RAG_RANKING_EVALUATION_V2_2026-10-25.md').write_text(markdown(payload),encoding='utf-8')
    print(json.dumps({'overall_rows':len(overall),'query_metric_rows':len(metric_rows),'context_review_rows':len(case_summary),
                      'failure_examples':len(examples),'production_unchanged':True},ensure_ascii=False))


def findings(data):
    def get(memory,noise):
        return next(r for r in data['overall'] if r['memory']==memory and r['noise']==noise and r['size']==10000
                    and r['stage']=='production_ranked' and r['k']==5 and r['mode']=='standard')
    lines=['## 先看结论','']
    for memory,label in [('semantic','语义记忆'),('episodic','历史对话')]:
        low,high=get(memory,'low'),get(memory,'high')
        lines.append(f'- 万条{label}：低干扰Recall@5 {low["recall"]*100:.2f}%，高混淆{high["recall"]*100:.2f}%；NDCG@5分别为{low["ndcg"]:.4f}、{high["ndcg"]:.4f}。此差异需结合干扰构造解释，不能只归因于条数。')
    for ctx in data['contexts']:
        if ctx['noise']=='high' and ctx['size']==10000:
            lines.append(f'- {STAGES[ctx["stage"]]}（{ctx["memory"]}，万条高干扰）：资料Recall {ctx["recall"]*100:.2f}%，自动足以回答率{ctx["automatic_sufficiency"]*100:.2f}%；无答案非空率{ctx["negative_nonempty_rate"]*100:.2f}%。命中文档与保留有效内容必须分开判断。')
    lines.append('- 批量/逐条Embedding严格数值一致性抽查6项未通过；另做96题、100条核心资料的排序敏感性对照，不把批量基线冒充逐条编码线上效果的精确复刻。')
    return '\n'.join(lines)+'\n\n'


def sensitivity_section(data):
    part=data['embedding_sensitivity']
    lines=['## 批量 / 逐条编码敏感性','',
        f'六条严格数值检查没有达到预设容差，原始失败状态保留，未放宽阈值。在196段文本的扩展抽查中，两种形式最低余弦相似度{part["min_cosine"]:.8f}，最大单坐标差{part["max_abs_delta"]:.8f}。',
        '两条文本的同格式重复调用中，单条重复、批量重复各自完全一致；样本很少，不能据此证明服务普遍确定，也不能确认差异机制。','',
        '从8类正例各抽10题、无答案抽16题，合计96题，在全部8个规模/干扰组合下比较两种对照：仅问题改逐条、核心100条资料和问题都改逐条；新增噪声仍用批量向量。下表为万条、K=5，排序一致率含96题，指标差值只含80道正例，差值为对照减主基线。','',
        '|干扰|对照|Top5排序完全一致|集合平均重合|Recall@5变化pp|NDCG@5变化|',
        '|---|---|---:|---:|---:|---:|']
    for row in part['summary']:
        if row['size']==10000 and row['k']==5:
            lines.append(f'|{row["noise"]}|{row["mode"]}|{row["exact_order_agreement"]*100:.2f}%|{row["mean_set_overlap"]*100:.2f}%|{row["mean_metric_deltas"]["recall"]*100:+.2f}|{row["mean_metric_deltas"]["ndcg"]:+.4f}|')
    lines += ['', '这不是全量10,000条逐条重建，不能排除未复测噪声向量的影响。精确复现应使用本轮缓存向量及已记录哈希，或按同一种调用形式重建全部向量。主基线与敏感性对照分开保存，未混平均。','']
    return '\n'.join(lines)+'\n'


def markdown(data):
    def pct(x):return f'{x*100:.2f}%'
    def get(memory,noise,size,k=5):
        return next(r for r in data['overall'] if r['memory']==memory and r['noise']==noise and r['size']==size
                    and r['stage']=='production_ranked' and r['k']==k and r['mode']=='standard')
    lines=['# RAG排序指标深度评测：冻结基线V2（2026-10-25）','',
        '**本轮仅增加评测代码与报告，未修改生产检索逻辑。** 132个生产文件在运行前后校验SHA256一致；当前工作区并非干净提交，完整文件哈希见冻结清单。本评测未生成新安装包。','',
        '## 测试设计','',
        '- 每种记忆分别测试100、1,000、5,000、10,000条已存储资料；低相似噪声与高混淆噪声两组，每组都保留相同100条核心资料，规模之间嵌套。10,000指单种记忆条数，并非10,000维。',
        '- 规模统计包含归档记录；语义检索排除归档，历史对话检索没有归档过滤，因此两者合格候选数量不同；`corpora.csv`另列存储量、归档量、可检索量及类别/身份/年份分布，不把总记录数冒充有效候选数。',
        '- 每个规模、每种干扰强度都跑全部600题：语义记忆400题（320正例、80无答案），历史对话200题（160正例、40无答案），合计4,800个题目×规模×干扰组合；这些不是4,800个独立用户意图。',
        '- 正例包括精确事实、同义改写、口语、错别字、长问题、多事实与条件、完整列举、时间版本8类；每格语义每类40题、历史对话每类20题。历史对话每类未达到“几十题”的上沿，明确保留此样本限制。',
        '- 模拟主体具有40段教育/项目/工作/荣誉/技能训练/志愿活动经历、10组偏好变迁，正例覆盖全部7个语义类别；历史对话包含20个讨论主题及10组偏好变迁；不存在真实个人资料。',
        '- 高干扰新增资料中70%为构造的近义混淆项（他人经历、招募、假设、归档摘录、取消计划、旁听及他人偏好），30%与低干扰组使用同类生活随记；低组内容模板较重复，属于受控压力实验。',
        '- 测试题和标签在检索前冻结，未复用旧版49条/44题基准；查询不是旧题的简单复制。开发评测器时可以修复指标/采集错误，禁止根据这些题改生产逻辑后仍将其称为未见测试。',
        '- 预跑的资料复核发现“新偏好重复旧值”和“生活随记轮换类别”两处设计干扰，另在设计审查时补齐技能/活动正例和高干扰主题采样；正式结果以revision=3重新冻结并全量重跑。两个旧预跑目录保留但不混入正式指标；未据此调节生产检索。最终生活随记统一other，高混淆项按主题归类。','',
        '## 冻结配置','',
        f'- 嵌入模型：`{data["frozen"]["embedding"]["model"]}`，实测2560维；使用真实服务批量编码，float32缓存，不用随机向量替代；请求文本不添加检索指令，但批量与逐条形式存在实测数值差异。',
        '- 已存储MemoryItem作为文档单位，不在评测中二次分块；导入器当前2600字符/块、最多30块属于配置说明，本轮不测文档抽取和入库质量。',
        '- 原始向量：NumPy精确余弦排序，过滤归档和无效向量行；生产排序：先取余弦TopK，再用`0.85×归一化相似度+0.15×重要度`重排；无学习型重排模型，无已校准拒绝阈值。',
        '- K取1、3、5、10、20，另加50诊断候选池；生产排序分别请求每个K，不能把Top50截断当成K=5请求。',
        '- 当前Agent工具实际先检索12条，聚合且命中类别才整类补全，单页100条、累计100个来源、文字60,000字符、单条6,000字符；本轮测新任务首次工具返回，未测模型自主翻页。',
        '- 传统问答默认4条，类别/聚合时扩至14并按类别补全；提示词中语义预算60,000字符、历史对话8,000字符、单条约6,000字符；直接解析实际生成提示词核对保留了哪些来源。',
        '- 为分离归因，语义评测时历史对话为空，历史对话评测时语义记忆为空，工作记忆为空；混合三层竞争不在本轮范围内。','',
        '## 标注和指标口径','',
        '- 相关等级：2=直接证据，1=指定经历的部分证据（如存在/参与信息，无法独立回答全部字段），0=不相关或不符合身份、状态、时间；所有新增噪声为0。未显式列出的文档一律0，此规则仅因本合成世界是封闭可验证的。',
        '- 标准Precision/Recall/Hit/MRR将等级≥1视为相关，另给等级=2的严格版本；NDCG按`2^等级−1`计收益、`log2(排名+1)`折扣，并以理想排序归一化。',
        '- Precision@K=前K条相关数量/K，缺失位置也占分母；Recall@K=前K条相关数量/全部相关数量；Hit@K=是否至少命中1条；MRR@K=前K条第一条相关资料排名倒数的按题平均。',
        '- MRR(full)单独基于完整合格候选排序计算，绝不将MRR@50冒充无截断MRR；工具/提示词只有已返回上下文，无全库MRR。',
        '- 所有平均按题等权；Precision额外按所需相关资料1条、2–3条、4条以上分组，同时报告理论上限`min(K,R)/K`与达成率`命中数/min(K,R)`，后者不能替代标准Precision。',
        '- 无答案题不纳入正例Recall/MRR/NDCG平均，单独报告非空返回率和平均无关候选条数；本轮不评价模型是否最终拒答。',
        '- 时间判断以查询意图为准：问现在时已更新旧值为0，而不是部分相关；问过去时旧值为2；问变化过程时新旧两条都是必需证据。偏好记录写明生效/替代时间。',
        '- 相同文档ID只计1次，完整事实另按证据组和必要字段覆盖度核对，避免把重复文档数量当成独立事实数。',
        '- 95%区间使用1,000次按锚点族聚类bootstrap；变体一起重采样。聚合题与其他题仍可能共享事实，因此这些区间只描述固定合成基准内部波动，不代表真实用户总体置信度。','',
        '指标口径参考：[Stanford信息检索教材](https://nlp.stanford.edu/IR-book/html/htmledition/evaluation-of-ranked-retrieval-results-1.html)、[Sentence Transformers评测器文档](https://www.sbert.net/docs/package_reference/sentence_transformer/evaluation.html)。本报告明确采用指数增益NDCG，避免与线性增益版本混用。','',
        '## 生产检索排序：K=5','',
        '|记忆|干扰|条数|Precision@5|Recall@5|Hit@5|MRR@5|NDCG@5|MRR(full)|',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for memory in ('semantic','episodic'):
        for noise in ('low','high'):
            for size in (100,1000,5000,10000):
                r=get(memory,noise,size)
                vals=[pct(r[f]) for f in ('precision','recall','hit')]+[f'{r[f]:.4f}' for f in ('mrr_at_k','ndcg','mrr_full')]
                lines.append('|'+ '|'.join(['语义' if memory=='semantic' else '历史对话','低' if noise=='low' else '高',str(size),*vals])+'|')
    lines += ['', '## 固定K以外：最终上下文与证据完整性','',
              '|记忆|干扰|条数|路径|资料Recall|资料Precision|证据组Recall|关键字段覆盖|自动足以回答率|平均资料数|无答案非空率|',
              '|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in data['contexts']:
        if r['size'] not in (100,10000):continue
        lines.append('|'+ '|'.join(['语义' if r['memory']=='semantic' else '历史对话',r['noise'],str(r['size']),STAGES[r['stage']],
            *[pct(r[f]) for f in ('recall','precision','evidence_group_recall','literal_fact_recall','automatic_sufficiency')],
            f'{r["mean_returned"]:.1f}',pct(r['negative_nonempty_rate'])])+'|')
    lines += ['', '**“自动足以回答”只表示正确来源及指定字段均进入上下文，不代表模型实际回答正确，也不是人工Faithfulness。** `query-context-review.csv`预留人工是否足以回答和标注复核字段，初始为空；后续可在不重建测试集的情况下补充人工/独立评审。','',
              '## 本地耗时','',
              '|记忆|干扰|条数|路径|样本数|P50 ms|P95 ms|', '|---|---|---:|---|---:|---:|---:|']
    for r in data['latency']:
        if r['stage']!='production_ranked':continue
        lines.append(f'|{r["memory"]}|{r["noise"]}|{r["size"]}|生产K=5|{r["n"]}|{r["p50"]:.2f}|{r["p95"]:.2f}|')
    lines += ['', '每题测量一次已热索引调用，报告不同问题的耗时分布；不是同一问题重复上千次的均值。原始向量另记录每个新矩阵第一次建立范数缓存的耗时，但单个冷样本不足以计算冷P95。后台真实嵌入生成与本地跑分分开执行，后者只用真实缓存向量。','',
              f'累计缓存构建记录{data["embedding_requests"]["batches"]}个批量请求，编码{data["embedding_requests"]["texts"]:,}段文本，服务返回总Token {data["embedding_requests"]["tokens"]:,}；包含预跑修正前现已弃用的部分文本，批量一致性探针另计。这是资料构建成本，不是单次用户检索耗时。','',
              '## 分析建议与后续实验','',
              '1. 先看高/低干扰差值，再看100→10,000规模变化；本设计中正确答案条数固定，退化主要反映干扰增加，不能解释为所有真实长期记忆的自然退化曲线。',
              '2. 对照原始余弦与生产排序，判断重要度混合是否把强相关项后移；需要更改权重时另建开发集，并保留本轮冻结结果。',
              '3. 若资料Recall高而严格Recall/关键字段覆盖低，检查部分相关记录、来源截断和类别补全带来的噪声，不能仅扩大K。',
              '4. 时间题后续可单测时间/身份/执行状态过滤；先观察错例，不把未经校准的元数据筛选直接上线。',
              '5. 拒绝阈值需要独立开发负例集，联合观察无关返回率和正例误拒率；当前本轮无答案题保持为测试集。',
              '6. 加入真实脱敏问题、多种语料生成方式、多个噪声种子及独立人工标注，再评价外部有效性；历史对话应扩充主题数量，而不是只增加同义改写。','',
              '## 局限','']
    lines += ['- '+value for value in data['limitations']]
    lines += ['', '## 文件与复现','',
              '- [离线交互看板](evaluation/rag-ranking-v2/dashboard.html)',
              '- [完整结果JSON](evaluation/rag-ranking-v2/ranking-results.json)、[冻结配置](evaluation/rag-ranking-v2/frozen-baseline.json)',
              '- [总体指标CSV](evaluation/rag-ranking-v2/overall.csv)、[按题型](evaluation/rag-ranking-v2/by-kind.csv)、[按领域](evaluation/rag-ranking-v2/by-domain.csv)、[按时间意图](evaluation/rag-ranking-v2/by-time-intent.csv)、[按所需资料数](evaluation/rag-ranking-v2/by-required-count.csv)、[成对差值与区间](evaluation/rag-ranking-v2/paired-deltas.csv)',
              '- [所有K逐题指标](evaluation/rag-ranking-v2/query-metrics-all-k.csv)、[上下文与人工复核接口](evaluation/rag-ranking-v2/query-context-review.csv)',
              '- [测试题](evaluation/rag-ranking-v2/queries.csv)、[三级相关性标注](evaluation/rag-ranking-v2/qrels.csv)、[失败样例](evaluation/rag-ranking-v2/failure-examples.json)',
              '- [编码敏感性逐题JSON](evaluation/rag-ranking-v2/embedding-sensitivity.json)、[敏感性汇总CSV](evaluation/rag-ranking-v2/embedding-sensitivity.csv)、[严格数值检查原始失败](evaluation/rag-ranking-v2/single-batch-validation.json)',
              '- `evaluation/rag-ranking-v2/raw/`保存全部合成资料、核心测试集与16个单元原始JSONL的gzip压缩副本；模型向量缓存位于忽略的build目录，不含密钥。','',
              '```powershell',
              'backend/.venv/Scripts/python.exe -m unittest backend.tests.test_ranking_benchmark -v',
              'backend/.venv/Scripts/python.exe -m backend.evaluation.ranking_benchmark prepare',
              'backend/.venv/Scripts/python.exe -m backend.evaluation.ranking_benchmark embed',
              'backend/.venv/Scripts/python.exe -m backend.evaluation.ranking_validation',
              'backend/.venv/Scripts/python.exe -m backend.evaluation.ranking_sensitivity fetch',
              'backend/.venv/Scripts/python.exe -m backend.evaluation.ranking_benchmark run',
              'backend/.venv/Scripts/python.exe -m backend.evaluation.ranking_sensitivity run',
              'backend/.venv/Scripts/python.exe -m backend.evaluation.ranking_report',
              '```','',
              'prepare会拒绝覆盖不同源码或数据的既有冻结目录；embed按模型/服务配置哈希与文本SHA256复用真实向量；run按已完成文件哈希恢复，严禁以关键词降级冒充向量结果。`ranking_validation`本次非零退出码表示严格数值检查未通过，应保留失败、继续敏感性对照，不改阈值掩盖它。新版本应指定新的`--output`目录。','']
    return '\n'.join(lines).replace('## 测试设计',findings(data)+'## 测试设计',1).replace('## 分析建议与后续实验',sensitivity_section(data)+'## 分析建议与后续实验',1)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',default='build/rag-ranking-evaluation-v2-complete')
    p.add_argument('--dest',default='docs/evaluation/rag-ranking-v2')
    args=p.parse_args();assemble(Path(args.source),Path(args.dest))


if __name__=='__main__':main()

"""Paired before/after reports; keeps the original V2 evidence untouched."""
from __future__ import annotations

import csv
import gzip
import json
import re
import shutil
import statistics
from collections import defaultdict
from pathlib import Path

from .optimization_benchmark import BASE,OLD,ROOT,load,save,sha
from .ranking_metrics import bootstrap,need_group

DEST=ROOT/'docs/evaluation/rag-optimization-v3'
FIELDS=('precision','recall','hit','mrr_at_k','ndcg','precision_ceiling','precision_ceiling_attainment')


def write_csv(path,rows):
    if not rows:return
    keys=list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=keys);w.writeheader()
        for r in rows:w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()})


def distribution(values):
    import numpy as np
    return dict(n=len(values),p50=float(np.percentile(values,50)),p95=float(np.percentile(values,95))) if values else {}


def collect():
    from .ranking_benchmark import source_hashes
    policy=load(BASE/'optimization-policy-frozen.json')
    if source_hashes()!=policy['source_sha256']:raise ValueError('Frozen production changed')
    DEST.mkdir(parents=True,exist_ok=True);archive=DEST/'raw';archive.mkdir(exist_ok=True)
    queries={}
    for split,path in [('original',OLD/'dataset.json'),('development',BASE/'development.json'),('prospective',BASE/'prospective.json'),('confirmation',BASE/'confirmation.json')]:
        for q in load(path)['queries']:queries[(split,q['id'])]=q
    groups=defaultdict(list);subgroups=defaultdict(list);needs=defaultdict(list);contexts=defaultdict(list);negatives=defaultdict(list)
    pairs={};timing=defaultdict(dict);failures=[];integrity={};case_rows=[]
    csvpath=DEST/'query-metrics.csv'
    keys=['split','variant','memory','noise','size','query_id','kind','stage','k','mode',*FIELDS,'gold_count','positive_empty','negative_nonempty','ids']
    with csvpath.open('w',encoding='utf-8-sig',newline='') as stream:
      writer=csv.DictWriter(stream,fieldnames=keys);writer.writeheader();metric_count=0
      sources=[('original','baseline',OLD/'runs'),('original','optimized',BASE/'optimized-release/original'),
               ('prospective','baseline',BASE/'baseline/prospective'),('prospective','optimized',BASE/'optimized-release/prospective'),
               ('confirmation','baseline',BASE/'baseline/confirmation'),('confirmation','optimized',BASE/'optimized-release/confirmation')]
      for split,variant,folder in sources:
        files=sorted(folder.glob('*.jsonl'))
        expected=8 if split=='confirmation' else 16
        if len(files)!=expected:raise ValueError(f'Expected{expected} complete cells in {folder}')
        for path in files:
          marker=load(path.with_suffix('.done.json'))
          if marker['sha256']!=sha(path.read_bytes()):raise ValueError('Raw run hash changed')
          integrity[f'{split}/{variant}/{path.name}']=marker['sha256']
          with path.open(encoding='utf-8') as f:
            for line in f:
              r=json.loads(line);q=queries[(split,r['query_id'])]
              if r['stage'] not in ('production_ranked','keyword_fallback','tool_context','legacy_prompt'):continue
              base=dict(split=split,variant=variant,memory=r['memory'],noise=r['noise'],size=r['size'],query_id=q['id'],kind=q['kind'],stage=r['stage'],k=r['k'])
              identifier=(split,r['memory'],r['noise'],r['size'],q['id'],r['stage'],r['k'])
              if not r['k']:
                raw=r.get('context',r)
                automatic=raw.get('automatic_context_sufficient',raw.get('automatic_sufficiency'))
                row={**base,'recall':r.get('context_recall'),'evidence_recall':raw.get('evidence_group_recall'),
                     'field_recall':raw.get('literal_fact_recall'),'automatic_sufficiency':automatic,'returned':len(r['ids']),
                     'positive_empty':not r['ids'] if q['grades'] else None,'negative_nonempty':bool(r['ids']) if not q['grades'] else None,
                     'human_context_sufficient':None,'human_label_review':None,'ids':r['ids'],'details':r.get('details',{})}
                case_rows.append(row);contexts[(split,variant,r['memory'],r['noise'],r['size'],r['stage'])].append(row)
                continue
              # Same question IDs from the baseline timing replay make the latency
              # comparison paired; final timing summary intersects these keys.
              if r['stage']=='production_ranked' and r['k']==5 and variant=='optimized':timing[(split,variant,r['memory'],r['noise'],r['size'])][q['id']]=r['ms']
              for mode,key in (('standard','metrics'),('strict','strict_metrics')):
                values=r[key];row={**base,'mode':mode,'ids':json.dumps(r['ids'],ensure_ascii=False)}
                if values:
                  cluster=q['cluster']
                  if q['kind']=='temporal':cluster=q['memory']+'-preference-'+re.sub(r'(old|new)$','',next(iter(q['grades'])))
                  entry={**values,'cluster':cluster,'positive_empty':not bool(r['ids'])}
                  g=(split,variant,r['memory'],r['noise'],r['size'],r['stage'],r['k'],mode)
                  groups[g].append(entry);subgroups[g+(q['kind'],)].append(entry);needs[g+(need_group(values['gold_count']),)].append(entry)
                  row.update({f:values[f] for f in FIELDS});row['gold_count']=values['gold_count'];row['positive_empty']=not bool(r['ids'])
                  if mode=='standard':pairs.setdefault(identifier,{})[variant]={'metrics':values,'ids':r['ids'],'cluster':cluster}
                else:
                  row['negative_nonempty']=bool(r['ids']);row['gold_count']=0
                  if mode=='standard':negatives[(split,variant,r['memory'],r['noise'],r['size'],r['stage'],r['k'])].append(bool(r['ids']))
                writer.writerow(row);metric_count+=1
          with path.open('rb') as src,gzip.open(archive/f'{split}-{variant}-{path.name}.gz','wb') as dest:shutil.copyfileobj(src,dest)
    names=('split','variant','memory','noise','size','stage','k','mode')
    overall=[];by_kind=[];by_need=[]
    for key,rows in sorted(groups.items()):
        overall.append(dict(zip(names,key))|{f:statistics.mean(r[f] for r in rows) for f in FIELDS}|
            {'n':len(rows),'positive_empty':statistics.mean(r['positive_empty'] for r in rows),'ci95':bootstrap(rows,FIELDS)})
    for target,source,name in ((by_kind,subgroups,'kind'),(by_need,needs,'required_count')):
      for key,rows in sorted(source.items()):target.append(dict(zip(names+(name,),key))|{f:statistics.mean(r[f] for r in rows) for f in FIELDS}|{'n':len(rows)})
    deltas=defaultdict(list)
    for key,part in pairs.items():
        if set(part)!= {'baseline','optimized'}:raise ValueError('Unpaired quality row')
        split,memory,noise,size,qid,stage,k=key;old=part['baseline'];new=part['optimized']
        row={f:new['metrics'][f]-old['metrics'][f] for f in FIELDS}|{'cluster':new['cluster']}
        deltas[(split,memory,noise,size,stage,k)].append(row)
        if stage=='production_ranked' and k==5 and (new['metrics']['recall']<1 or new['metrics']['ndcg']<.99):
            q=queries[(split,qid)]
            failures.append(dict(split=split,memory=memory,noise=noise,size=size,query_id=qid,kind=q['kind'],query=q['query'],grades=q['grades'],
                old_ids=old['ids'],new_ids=new['ids'],old_recall=old['metrics']['recall'],new_recall=new['metrics']['recall'],
                old_ndcg=old['metrics']['ndcg'],new_ndcg=new['metrics']['ndcg'],recall_delta=row['recall']))
    paired=[dict(zip(('split','memory','noise','size','stage','k'),key))|{f:statistics.mean(r[f] for r in rows) for f in FIELDS}|
            {'n':len(rows),'ci95':bootstrap(rows,FIELDS)} for key,rows in sorted(deltas.items())]
    context_summary=[]
    for key,rows in sorted(contexts.items()):
        pos=[r for r in rows if r['recall'] is not None];neg=[r for r in rows if r['negative_nonempty'] is not None]
        context_summary.append(dict(zip(('split','variant','memory','noise','size','stage'),key))|
            {field:statistics.mean(r[field] for r in pos if r[field] is not None) if any(r[field] is not None for r in pos) else None
             for field in ('recall','evidence_recall','field_recall','automatic_sufficiency','returned','positive_empty')}|
            {'n_positive':len(pos),'n_negative':len(neg),'negative_nonempty':statistics.mean(r['negative_nonempty'] for r in neg) if neg else None})
    negative_summary=[dict(zip(('split','variant','memory','noise','size','stage','k'),key))|{'n':len(values),'nonempty_rate':statistics.mean(values)} for key,values in sorted(negatives.items())]
    # Fresh prospective baseline timing comes from its complete production run.
    for split in ('prospective','confirmation'):
     for path in (BASE/'baseline'/split).glob('*.jsonl'):
      for line in path.read_text(encoding='utf-8').splitlines():
        r=json.loads(line)
        if r['stage']=='production_ranked' and r['k']==5:timing[(split,'baseline',r['memory'],r['noise'],r['size'])][r['query_id']]=r['ms']
    for path in (BASE/'baseline-timing/original').glob('*.jsonl'):
      for line in path.read_text(encoding='utf-8').splitlines():
        r=json.loads(line);timing[('original','baseline',r['memory'],r['noise'],r['size'])][r['query_id']]=r['ms']
    latency=[]
    for key,values in sorted(timing.items()):
        split,variant,memory,noise,size=key
        other=timing[(split,'baseline' if variant=='optimized' else 'optimized',memory,noise,size)]
        matched=set(values)&other.keys()
        if not matched:raise ValueError('Missing paired timing')
        latency.append(dict(zip(('split','variant','memory','noise','size'),key))|distribution([values[qid] for qid in matched])|
            {'scope':'paired question IDs; warm local index, ranking memo cleared, no network/generation'})
    for name,rows in [('overall',overall),('by-kind',by_kind),('by-required-count',by_need),('paired-deltas',paired),('contexts',context_summary),('query-context-review',case_rows),('negatives',negative_summary),('latency',latency),('failures',failures)]:write_csv(DEST/(name+'.csv'),rows)
    write_csv(DEST/'queries.csv',[{'split_group':split,**q} for (split,_),q in queries.items()])
    payload=dict(overall=overall,by_kind=by_kind,by_need=by_need,paired=paired,contexts=context_summary,negatives=negative_summary,latency=latency,
        failures=failures,counts={'metric_rows':metric_count,'context_rows':len(case_rows),'old_test':600,'new_regression':360,'confirmation':360,'development':360},policy=policy,
        calibration=load(BASE/'development-calibration-final.json'),raw_sha256=integrity)
    save(DEST/'comparison.json',payload);save(DEST/'frozen-policy.json',policy)
    for name in ('dataset-frozen.json','development-calibration-final.json','development-lexical-calibration.json','preflight-data-notes.json','resources.json','round1-policy-frozen.json','round2-policy-frozen.json','round1-development-calibration.json'):
        shutil.copy2(BASE/name,DEST/name)
    for split in ('development','prospective','confirmation'):
        for path in [BASE/(split+'.json'),*BASE.glob(split+'-*.jsonl')]:
            with path.open('rb') as src,gzip.open(archive/(path.name+'.gz'),'wb') as dest:shutil.copyfileobj(src,dest)
    import difflib,tarfile
    with tarfile.open(archive/'baseline-source.tar.gz','w:gz') as tar:
        for rel in policy['baseline_source_sha256']:tar.add(BASE/'baseline-source'/rel,arcname=rel)
    diffs=[]
    for rel in policy['changed_files']:
        old=BASE/'baseline-source'/rel
        before=old.read_text(encoding='utf-8').splitlines(keepends=True) if old.exists() else []
        diffs.extend(difflib.unified_diff(before,(ROOT/rel).read_text(encoding='utf-8').splitlines(keepends=True),fromfile='before/'+rel,tofile='after/'+rel))
    (DEST/'code-changes.diff').write_text(''.join(diffs),encoding='utf-8')
    round1=[]
    for split in ('original','prospective'):
      for path in (BASE/'optimized'/split).glob('*.jsonl'):
        rows=[json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        rows=[r for r in rows if r['stage']=='production_ranked' and r['k']==5 and r['metrics']]
        round1.append({'split':split,'cell':path.stem,**{field:statistics.mean(r['metrics'][field] for r in rows) for field in FIELDS},'positive_empty':statistics.mean(not bool(r['ids']) for r in rows)})
        with path.open('rb') as src,gzip.open(archive/f'round1-{split}-{path.name}.gz','wb') as dest:shutil.copyfileobj(src,dest)
    write_csv(DEST/'round1-rejected.csv',round1)
    round2=[]
    for split in ('original','prospective'):
      for path in (BASE/'optimized-final'/split).glob('*.jsonl'):
        rows=[json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        rows=[r for r in rows if r['stage']=='production_ranked' and r['k']==5 and r['metrics']]
        round2.append({'split':split,'cell':path.stem,**{field:statistics.mean(r['metrics'][field] for r in rows) for field in FIELDS},'positive_empty':statistics.mean(not bool(r['ids']) for r in rows)})
        with path.open('rb') as src,gzip.open(archive/f'round2-{split}-{path.name}.gz','wb') as dest:shutil.copyfileobj(src,dest)
    write_csv(DEST/'round2-rejected.csv',round2)
    (DEST.parent.parent/'RAG_OPTIMIZATION_2026-10-26.md').write_text(markdown(payload),encoding='utf-8')
    template=Path(__file__).with_name('optimization_dashboard.html').read_text(encoding='utf-8')
    dashboard={k:payload[k] for k in ('overall','by_kind','by_need','contexts','negatives','latency','failures','counts')}
    (DEST/'dashboard.html').write_text(template.replace('__DATA__',json.dumps(dashboard,ensure_ascii=False).replace('</','<\\/')),encoding='utf-8')
    print(json.dumps({'exported':str(DEST),'metric_rows':metric_count,'contexts':len(case_rows),'quality_pairs':len(pairs)},ensure_ascii=False))


def markdown(data):
    def pct(x):return f'{x*100:.2f}%'
    def row(split,variant,memory,noise,size):return next(r for r in data['overall'] if (r['split'],r['variant'],r['memory'],r['noise'],r['size'],r['stage'],r['k'],r['mode'])==(split,variant,memory,noise,size,'production_ranked',5,'standard'))
    lines=['# RAG优化与独立复测（2026-10-26）','',
        '本轮实际修改生产检索，共5个生产文件；模型、数据格式及既有记忆保持兼容，不需要重新入库。原V2报告、缓存和原始结果保持不变。没有重建安装包，也没有修改正在安装使用的软件或真实个人资料。','',
        '## 实现','',
        '1. 语义检索采用固定128条向量候选与128条BM25关键词候选的联合池，使用相对关键词分数、排名融合、加权词项覆盖和很小的重要度权重排序；扩大候选池而不是只在TopK内重排。',
        '2. 身份、参与状态与时间范围进行保守筛选：明确他人、非实际经历及已失效偏好不会作为当前本人事实；询问朋友、计划或历史时采用相应范围，混合正反陈述保留。规则仅使用原文和已有业务元数据，不读取测试标签、synthetic、family、difficulty。',
        '3. 历史对话建立账户内存倒排索引，写入、更新、删除、清空及替换数据后失效；后续查询复用分词、词频与证据特征，避免每题重扫分词。',
        '4. 类别补全只用于明确聚合问题，并经过同一身份/时间/主题检查；工具coverage改为scope_filtered_category，避免宣称未经验证的整类完整性。',
        '5. 长资料采用可追溯原文摘录，保留开头、结尾和相关中间段落，标明省略；不改写事实、不改变磁盘原文。','',
        '## 实验隔离与口径','',
        '- 开发360题用于调试和参数选择，第一轮另冻结新增360题（语义240、历史对话120）作为prospective复测；这批题经过首轮反馈后，最终只作为新增回归对照。',
        '- 首轮未通过回归门槛：旧基准万条低干扰语义Recall@5从90.94%降至60.70%，正例空返回率25%。该失败未删除，见round1-rejected.csv、round1-policy-frozen.json和raw/round1-*。修正覆盖分母被陌生说明文字支配的问题，并处理无需文字匹配的普通类别列举。',
        '- 修正前再建立全新confirmation360题，更换实体、数量及噪声种子，增加独立说明文字；中间版本曾计算该套数据但没有查看排序及指标；最终生产代码在查看确认结果前冻结，并以optimized-release重新全量执行。该套在1,000与10,000条、两种干扰下全量比较两版。它仍共享合成设计，不称第三方盲测。',
        '- 第二轮旧题万条低干扰语义Recall@5仍仅76.95%，因此又按旧回归用例修正历史偏好有效期：截至日期按区间判断并测试月份边界；向量候选也先筛掉明确不符范围的资料，增加词项与前5向量共同支持时的保留规则（覆盖≥0.04）。保留第二轮结果round2-rejected.csv，确认集未用于这些诊断。',
        '- 原600题和新增360题均在100/1,000/5,000/10,000条、低/高两种干扰下测试；开发集不并入测试均值。原600题此前已公开分析，因此只能作为回归对照，不能再称全新盲测。',
        '- 原基准baseline质量复用完整V2原始记录，优化版使用相同资料与缓存向量；新增题的baseline使用本轮改动前源码快照重新执行，与优化版共享完全相同向量。正式排序使用真实服务缓存，不用随机向量。',
        '- 报告P/R/Hit/MRR@K/NDCG@K，K=1/3/5/10/20/50；保留等级≥1与仅等级2两种口径、相关数量分组、Precision理论上限。MRR@50不称作无截断MRR，固定候选池外未作全库排名保证。',
        '- 正例按题宏平均，无答案题单独报非空返回率；正例空返回率只表示直接返回空，不能代替所有错答/漏召回。',
        '- 聚类bootstrap1000次，时间偏好变体按同一偏好聚类；其余按事实锚点。聚合题仍与别题共享事实，区间仅反映固定合成基准内部波动。',
        '- 开发集扫描覆盖阈值0.08/0.10/0.14/0.18、语义补救0.70/0.78/0.85，目标为四个记忆/干扰单元等权的NDCG@5−0.5×负例非空率−0.25×正例空返回率；并列选择较保守补救阈值，整改后最终0.14与0.85；短查询覆盖下限0.18。各轮网格及冻结记录均保留；前5向量与最低0.04覆盖的共同支持条件为固定工程规则，没有通过确认集选参。',
        '- 新资料预检修正了重名同期经历和长文主体丢失，发生在新题任何排序之前；开发集随后修正否定句与长文长度惩罚。弃用文本可能仍留在嵌入缓存，正式语料按冻结文件确定。','',
        '## 万条资料：生产检索K=5','',
        '|题集|记忆|干扰|版本|P@5|R@5|Hit@5|MRR@5|NDCG@5|', '|---|---|---|---|---:|---:|---:|---:|---:|']
    for split in ('original','prospective','confirmation'):
      for memory in ('semantic','episodic'):
       for noise in ('low','high'):
        for variant in ('baseline','optimized'):
          r=row(split,variant,memory,noise,10000)
          lines.append('|'+ '|'.join([{'original':'旧600题','prospective':'新增回归360题','confirmation':'新确认360题'}[split],'语义' if memory=='semantic' else '历史对话',noise,variant,*[pct(r[f]) for f in ('precision','recall','hit')],f'{r["mrr_at_k"]:.4f}',f'{r["ndcg"]:.4f}'])+'|')
    lines+=['','## 规模变化：高干扰Recall@5','', '|题集|记忆|版本|100条|1000条|5000条|10000条|','|---|---|---|---:|---:|---:|---:|']
    for split in ('original','prospective','confirmation'):
     for memory in ('semantic','episodic'):
      for variant in ('baseline','optimized'):lines.append('|'+ '|'.join([split,memory,variant,*[('—' if split=='confirmation' and size in (100,5000) else pct(row(split,variant,memory,'high',size)['recall'])) for size in (100,1000,5000,10000)]])+'|')
    lines+=['','## 无答案与误拒：万条高干扰K=5','', '|题集|记忆|版本|无答案非空率|正例空返回率|','|---|---|---|---:|---:|']
    for split in ('original','prospective','confirmation'):
     for memory in ('semantic','episodic'):
      for variant in ('baseline','optimized'):
       n=next(r for r in data['negatives'] if (r['split'],r['variant'],r['memory'],r['noise'],r['size'],r['stage'],r['k'])==(split,variant,memory,'high',10000,'production_ranked',5))
       lines.append(f'|{split}|{memory}|{variant}|{pct(n["nonempty_rate"])}|{pct(row(split,variant,memory,"high",10000)["positive_empty"])}|')
    lines+=['','## 同题本地延迟','', '|题集|记忆|干扰|版本|条数|题数|P50 ms|P95 ms|','|---|---|---|---|---:|---:|---:|---:|']
    for r in data['latency']:
      if r['size']==10000:lines.append(f'|{r["split"]}|{r["memory"]}|{r["noise"]}|{r["variant"]}|10000|{r["n"]}|{r["p50"]:.2f}|{r["p95"]:.2f}|')
    lines+=['','原基准耗时在同日重新执行改动前快照，每单元40道按原题序等距抽取的问题；优化版耗时只取这相同40题。新增集两版均全量测量。每题测一次，索引预热、每个K清空排序缓存，不含网络嵌入、回答生成及并发压力；不能把本地P95称为端到端响应时间。首次索引构建时间另保存在原始done清单，不混入热检索分布。','',
        '## 最终上下文：万条高干扰','', '|题集|记忆|版本|路径|资料Recall|证据组Recall|自动足以回答率|平均资料数|','|---|---|---|---|---:|---:|---:|---:|']
    for r in data['contexts']:
      if r['noise']=='high' and r['size']==10000:lines.append('|'+ '|'.join([r['split'],r['memory'],r['variant'],r['stage'],pct(r['recall']),pct(r['evidence_recall']),pct(r['automatic_sufficiency']),f'{r["returned"]:.1f}'])+'|')
    regressions=[r for r in data['paired'] if r['stage']=='production_ranked' and r['k']==5 and (r['recall']<0 or r['ndcg']<0)]
    lines+=['','## 退步项与限制','',f'- 生产K=5的规模/干扰/题集单元中，Recall或NDCG下降的单元数：{len(regressions)}；详见paired-deltas.csv，未删除退步和失败样例。']
    for r in regressions:lines.append(f'- {r["split"]}/{r["memory"]}/{r["noise"]}/{r["size"]}：Recall差{r["recall"]*100:+.2f}个百分点，NDCG差{r["ndcg"]:+.4f}。')
    lines+=['- 受控模板资料和规则标注不代表真实个人记忆分布；两套新题虽有不同实体与措辞，仍由同一设计者生成，不是第三方自然流量或独立人工盲标。负例类型和主题数量有限。',
        '- 身份、否定和时间处理为保守规则，复杂引述、多人物同文及没有明确日期的资料仍可能判断错误；未知元数据不强行过滤，也不按最近时间覆盖所有历史。',
        '- 加权覆盖及语义补救阈值来自固定开发集，不是概率校准，也不保证任意模型同一阈值适用。高相似向量但词面完全不同的资料仍可能漏掉。',
        '- 固定候选池使TopK稳定，但全库复杂聚合仍依赖范围补全和分页；scope_filtered_category是规则筛选后的候选集合，不是人工确认的完整答案。',
        '- 自动上下文充分率检查正确证据及字段是否保留，不测模型最终生成、Faithfulness或拒答行为；人工复核字段留空。',
        '- 批量嵌入沿用V2已披露的数值差异限制；旧报告的6项严格批量/逐条一致性失败保持失败，本轮没有宣称修复服务端数值差异。',
        '- 本轮热检索耗时不覆盖首次索引构建、持久化写入放大和并发账户压力；内存索引增加运行内存，重启后重建，不迁移磁盘格式。','',
        '## 验证','',
        '完整后端单元测试508项：506通过、2项Windows符号链接权限跳过，0失败、0错误；日志见[evaluation/rag-optimization-v3/final-full-tests.log](evaluation/rag-optimization-v3/final-full-tests.log)。最终原题、新回归及确认集均要求生产源码哈希从开始到结束一致。看板另做离线交互与窄屏检查。','',
        '## 文件与复现','',
        '- [离线对比看板](evaluation/rag-optimization-v3/dashboard.html)、[完整结果JSON](evaluation/rag-optimization-v3/comparison.json)',
        '- [逐题指标](evaluation/rag-optimization-v3/query-metrics.csv)、[按题型](evaluation/rag-optimization-v3/by-kind.csv)、[按相关条数](evaluation/rag-optimization-v3/by-required-count.csv)、[成对差值及区间](evaluation/rag-optimization-v3/paired-deltas.csv)',
        '- [上下文复核表](evaluation/rag-optimization-v3/query-context-review.csv)、[无答案](evaluation/rag-optimization-v3/negatives.csv)、[延迟](evaluation/rag-optimization-v3/latency.csv)、[失败样例](evaluation/rag-optimization-v3/failures.csv)',
        '- [冻结策略](evaluation/rag-optimization-v3/frozen-policy.json)、[开发集网格](evaluation/rag-optimization-v3/development-calibration-final.json)、[首轮失败结果](evaluation/rag-optimization-v3/round1-rejected.csv)、[代码差异](evaluation/rag-optimization-v3/code-changes.diff)。raw目录包含原始评测、新增语料、首轮失败及改动前源码压缩副本。','',
        '```powershell',
        'backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark embed',
        'backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_calibration',
        'backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant optimized-release --split original',
        'backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant optimized-release --split prospective',
        'backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant baseline --split prospective --source-root "build/rag-optimization-v3/baseline-source"',
        'backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant baseline-timing --split original --source-root "build/rag-optimization-v3/baseline-source" --sample 40 --timing-only',
        'backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant optimized-release --split confirmation --scales 1000,10000',
        'backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_benchmark run --variant baseline --split confirmation --scales 1000,10000 --source-root "build/rag-optimization-v3/baseline-source"',
        'backend/.venv/Scripts/python.exe -m backend.evaluation.optimization_report','```','',
        '复现需原向量缓存；更换源码/资料或评测器版本必须采用新的variant或独立目录，不能覆盖冻结基线。baseline/prospective使用的早期评测器哈希已保存在原frozen.json；当前评测器新增确认集支持后，若重跑baseline命令应把variant换为baseline-replay，否则冻结检查会拒绝覆盖。参考：[Microsoft混合检索与排名融合](https://learn.microsoft.com/en-us/azure/search/hybrid-search-ranking)；本项目实现包含额外相对词项分数与覆盖权重，不称为纯RRF算法。','']
    return '\n'.join(lines)


if __name__=='__main__':collect()

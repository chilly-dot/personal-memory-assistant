"""Offline re-scoring of saved synthetic answers; never calls a model."""
import argparse
import csv
import hashlib
import html
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.evaluation.team_answers import dataset,score_answer,summarize


def rescore(report):
    docs,cases=dataset();by_case={c['id']:c for c in cases}
    titles={d['title']:d['id'] for d in docs}
    if len(titles)!=len(docs):raise ValueError('Fixture titles must be unique for archived ID recovery')
    mapping={d['id']:'not-retrieved:'+d['id'] for d in docs}
    for row in report['rows']:
        for identity,source in row.get('sources',{}).items():
            if source.get('title') in titles and identity.startswith('team:'):
                logical=titles[source['title']];actual=identity.split(':')[2]
                if not mapping[logical].startswith('not-retrieved:') and mapping[logical]!=actual:
                    raise ValueError('Inconsistent logical document mapping')
                mapping[logical]=actual
    rows=[]
    for row in report['rows']:
        case=by_case[row['id']]
        if case['query']!=row['query']:raise ValueError('Archived query differs from frozen case')
        task={'status':row['status'],'reply':row['reply'],'quality':row['quality'],'memory_sources':row['sources']}
        rows.append({**row,'original_metrics':row['metrics'],'metrics':score_answer(case,task,mapping)})
    return {'label':report['label'],'summary':summarize(cases,rows),'rows':rows,
            'original_sources':report['source_sha256'],'budget':report['budget'],
            'budget_at_start':report.get('budget_at_start'),
            'partition_limits':'Alternating cases share templates; confirmation is not blinded holdout.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reports',nargs='+',type=Path);parser.add_argument('--output',type=Path,default=Path('build/team-answer-comparison'))
    args=parser.parse_args();args.output=args.output.resolve()
    if not args.output.is_relative_to(ROOT/'build'):parser.error('Output must stay inside build/')
    results=[]
    for path in args.reports:
        result=rescore(json.loads(path.read_text(encoding='utf-8')))
        result['archived_report_sha256']=hashlib.sha256(path.read_bytes()).hexdigest();results.append(result)
    report={'paid_model_calls':False,'variants':results,'scorer_sha256':hashlib.sha256((ROOT/'backend/evaluation/team_answers.py').read_bytes()).hexdigest(),
            'review_status':'Core facts checked against synthetic labels; independent full claim-level faithfulness review remains pending.'}
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    with (args.output/'questions.csv').open('w',newline='',encoding='utf-8-sig') as stream:
        writer=csv.DictWriter(stream,fieldnames=['variant','id','kind','query','reply','status','ms','requests',
            'required_fact_recall','citation_precision','gold_citation_recall','refusal_signal','deterministic_pass','independent_review'])
        writer.writeheader()
        for variant in results:
            for row in variant['rows']:
                writer.writerow({**{k:row[k] for k in ('id','kind','query','reply','status','ms','requests')},
                    **{k:row['metrics'][k] for k in ('required_fact_recall','citation_precision','gold_citation_recall','refusal_signal','deterministic_pass')},
                    'variant':variant['label'],'independent_review':'pending'})
    cards=[]
    for variant in results:
        cards.append('<h2>'+html.escape(variant['label'])+'</h2><pre>'+html.escape(json.dumps(variant['summary'],ensure_ascii=False,indent=2))+'</pre>')
        for row in variant['rows']:
            sources=''.join('<details><summary>'+html.escape(identity+' '+source.get('title',''))+'</summary><pre>'+html.escape(source.get('text',''))+'</pre></details>' for identity,source in row['sources'].items())
            cards.append('<details><summary>'+html.escape(row['id']+' · '+row['query'])+'</summary><h3>回答</h3><pre>'+html.escape(row['reply'])+'</pre><h3>评分</h3><pre>'+html.escape(json.dumps(row['metrics'],ensure_ascii=False,indent=2))+'</pre><h3>已取得的原文证据</h3>'+sources+'</details>')
    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>真实 Agent 回答对照</title><style>body{max-width:1100px;margin:32px auto;padding:0 20px;font:16px/1.6 "Microsoft YaHei",sans-serif;background:#faf9f6;color:#202b35}details{background:white;border:1px solid #ddd;border-radius:10px;padding:14px;margin:10px 0}summary{cursor:pointer;font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.7 inherit}</style><h1>DeepSeek Flash 真实 Agent 回答对照</h1><p>固定合成资料，实际生产工具流程；非盲测。使用同一修正版评分器重评原始回答，无新增模型费用。日期等价匹配、来源 ID 和拒答信号不等于全文语义忠实度。逐条展开可核对回答与实际取得的原文。</p>'+''.join(cards)+'</html>'
    (args.output/'review.html').write_text(page,encoding='utf-8')
    print(json.dumps([{k:v for k,v in result.items() if k in ('label','summary')} for result in results],ensure_ascii=True))


if __name__=='__main__':main()

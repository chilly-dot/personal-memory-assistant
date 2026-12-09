"""Join independent evaluation layers without turning them into an invented score."""
from __future__ import annotations
import argparse
import ast
import csv
import hashlib
import json
import statistics
import subprocess
from collections import defaultdict
from datetime import datetime,timezone,timedelta
from pathlib import Path


def load(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def domain(path):
    path=path.replace('\\','/').removeprefix('backend/')
    if any(x in path for x in ('desktop','desktop_smoke')):return '桌面与升级'
    if path.startswith('pptgen/') or path=='api/ppt.py':return '学术PPT'
    if 'resume' in path:return '简历生成与导出'
    if any(x in path for x in ('accounts','backup','api/auth')):return '账号与备份'
    if any(x in path for x in ('todos','todo_chat','todo_memory')):return '待办'
    if any(x in path for x in ('career','interview','job_agent')):return '求职与面试Agent'
    if any(x in path for x in ('conversation_agent','agent_safety','tool_registry','tool_validation')):return '对话Agent与协议'
    if path.startswith('memory/') or 'vector_store' in path or 'jsonl_store' in path or path=='api/memory.py':return '记忆与检索'
    if any(x in path for x in ('general_tools','skills','api/tools')):return '通用工具与Skill'
    if path.startswith('llm/') or any(x in path for x in ('aihot','ocr','role_research','news')):return '模型与外部服务'
    if path in ('api/importer.py','api/attachments.py'):return '导入与附件'
    return '配置与运行基础'


def coverage(files):
    fields=('covered_lines','num_statements','covered_branches','num_branches','missing_lines','missing_branches')
    sums={k:sum(f['summary'].get(k,0) for f in files) for k in fields}
    sums['line_percent']=100*sums['covered_lines']/max(1,sums['num_statements'])
    sums['branch_percent']=100*sums['covered_branches']/max(1,sums['num_branches'])
    return sums


def judge_summary(evaluation):
    rows=[r for r in evaluation['answers'] if 'judge' in r]
    claims=[c for r in rows for c in r['judge']['claims']]
    positives=[r for r in rows if r.get('relevant')]
    negatives=[r for r in rows if not r.get('relevant')]
    return {'answers':len(rows),'claims':len(claims),
        'judge_supported_claims':sum(c.get('supported') is True for c in claims),
        'literal_evidence_verified_claims':sum(c.get('verified_supported',False) for c in claims),
        'literal_evidence_verified_ratio':sum(c.get('verified_supported',False) for c in claims)/max(1,len(claims)),
        'mean_relevance':statistics.mean(r['judge']['answer_relevance'] for r in positives),
        'mean_reference_coverage':statistics.mean(r['judge']['reference_coverage'] for r in positives),
        'correct_abstention':sum(r['judge'].get('correct_abstention') is True for r in negatives),
        'unanswerable_n':len(negatives),'judge_errors':sum('judge_error' in r for r in evaluation['answers']),
        'limitation':'Single configured model judges its own answers; literal quotation verification is a lower-bound proxy, not human-calibrated faithfulness.'}


def write_csv(path,rows):
    if not rows:return
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        fields=list(dict.fromkeys(key for row in rows for key in row))
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        for row in rows:writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in row.items()})


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',default='build/system-evaluation');p.add_argument('--output',default='docs/evaluation')
    args=p.parse_args();root=Path(args.root);out=Path(args.output);out.mkdir(parents=True,exist_ok=True)
    old=load(root/'baseline/results.json');new=load(root/'final/results.json')
    old_cov=load(root/'baseline/coverage.json');new_cov=load(root/'final/coverage.json')
    before=load(root/'deep-before/results.json');after=load(root/'deep-final/results.json');notice=load(root/'notice-final/results.json')
    rag_before=load('build/rag-evaluation-2026-10-25/results.json');rag_after=load(root/'rag-final/results.json')
    probe=load(root/'probe-after/results.json');probe_before=load(root/'probe-before/results.json')
    vector=load(root/'vector-comparison/results.json');artifacts=load(root/'artifacts/results.json')
    workflows=load(root/'workflows/results.json');ui=load(root/'ui/results.json');native=load(root/'native-desktop.json')
    groups=defaultdict(list);old_groups=defaultdict(list)
    for name,value in new_cov['files'].items():groups[domain(name)].append(value)
    for name,value in old_cov['files'].items():old_groups[domain(name)].append(value)
    modules=[]
    for name,values in groups.items():
        row={'domain':name,**coverage(values),'files':len(values)}
        previous=coverage(old_groups[name]);row['baseline_line_percent']=previous['line_percent'];row['line_delta_pp']=row['line_percent']-previous['line_percent']
        modules.append(row)
    modules.sort(key=lambda r:r['branch_percent'])
    files=[{'file':name.replace('\\','/'),'domain':domain(name),**coverage([value])} for name,value in new_cov['files'].items()]
    # This records entry into a route body, not complete route behavior coverage.
    covered_files={k.replace('\\','/'):v for k,v in new_cov['files'].items()};parsed={};endpoints=[]
    protected={(r['path'],r['method']):r['status'] for r in probe['unauthenticated_routes']}
    for route in new['routes']:
        if not route['path'].startswith('/api/'):continue
        file=route['handler_module'].replace('.','/')+'.py';entry=None
        if Path(file).exists():
            tree=parsed.setdefault(file,ast.parse(Path(file).read_text(encoding='utf-8')))
            node=next((n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==route['handler']),None)
            if node:
                body=[n for n in node.body if not (isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str))]
                entry=body[0].lineno if body else None
        visited=entry in covered_files.get(file,{}).get('executed_lines',[]) if entry else None
        for method in route['methods']:
            endpoints.append({'path':route['path'],'method':method,'handler':route['handler_module']+'.'+route['handler'],
                'body_entry_line':entry,'body_entered_in_regression':visited,'unauthenticated_status':protected.get((route['path'],method))})
    before_rows={r['query_id']:r for r in before['retrieval']['tool']['rows']};after_rows={r['query_id']:r for r in after['retrieval']['tool']['rows']}
    cases=[]
    for answer in after['answers']:
        bid=answer['id'];b=before_rows[bid];a=after_rows[bid];gold=set(a['relevant']);claims=answer.get('judge',{}).get('claims',[])
        cases.append({'id':bid,'kind':a['kind'],'query':a['query'],'gold_count':len(gold),
            'before_recall':len(set(b['ids'])&gold)/len(gold) if gold else None,
            'after_recall':len(set(a['ids'])&gold)/len(gold) if gold else None,
            'before_context_docs':len(b['ids']),'after_context_docs':len(a['ids']),
            'gold_ids':a['relevant'],'before_ids':b['ids'],'after_ids':a['ids'],
            'claims':len(claims),'literal_evidence_verified':sum(c.get('verified_supported',False) for c in claims),
            'judge_reference_coverage':answer.get('judge',{}).get('reference_coverage'),
            'answer':answer.get('answer','')})
    aggregate_recall=lambda obj:statistics.mean(len(set(r['ids'])&set(r['relevant']))/len(r['relevant']) for r in obj['retrieval']['tool']['rows'] if r['kind']=='aggregate')
    benchmark=vector['rows'][-1]
    metrics=[
        {'domain':'回归','metric':'回归测试数','before':old['tests'],'after':new['tests'],'unit':'项','scope':'包含2项跳过，详见测试明细'},
        {'domain':'覆盖率','metric':'后端语句覆盖率','before':coverage(old_cov['files'].values())['line_percent'],'after':coverage(new_cov['files'].values())['line_percent'],'unit':'%','scope':'自有后端；不含测试、评测、第三方PPT QA及子进程'},
        {'domain':'覆盖率','metric':'后端分支覆盖率','before':coverage(old_cov['files'].values())['branch_percent'],'after':coverage(new_cov['files'].values())['branch_percent'],'unit':'%','scope':'同上；前端及安装脚本未采集代码覆盖率'},
        {'domain':'RAG','metric':'正例完整上下文Recall','before':before['retrieval']['tool']['context_recall']*100,'after':after['retrieval']['tool']['context_recall']*100,'unit':'%','scope':'36个合成正例，按题宏平均；非全任务成功率'},
        {'domain':'RAG','metric':'聚合问题完整上下文Recall','before':aggregate_recall(before)*100,'after':aggregate_recall(after)*100,'unit':'%','scope':'6个聚合问题；候选扩展，非排序Top5指标'},
        {'domain':'RAG','metric':'情景摘要MRR@4','before':rag_before['diagnostics']['episodic_at_4']['metrics']['rr'],'after':rag_after['diagnostics']['episodic_at_4']['metrics']['rr'],'unit':'ratio','scope':'5个正例；另有1个无答案样本'},
        {'domain':'RAG','metric':'60条荣誉召回数','before':40,'after':rag_after['diagnostics']['category_cap_60']['returned'],'unit':'条','scope':'超过100条或6万字时主Agent明确报告预算限制'},
        {'domain':'性能','metric':'万条2560维向量检索P95','before':benchmark['before_ms']['p95'],'after':benchmark['after_ms']['p95'],'unit':'ms','scope':'40次交错比较，同进程同数据；热检索，不含模型网络耗时'},
        {'domain':'性能','metric':'万条检索临时内存峰值','before':benchmark['peak_temporary_bytes']['before']/1024**2,'after':benchmark['peak_temporary_bytes']['after']/1024**2,'unit':'MiB','scope':'tracemalloc独立测量，不是整个进程RSS'},
        {'domain':'已知缺口','metric':'无答案问题仍返回候选比例','before':100,'after':after['retrieval']['tool']['unanswerable_nonempty_rate']*100,'unit':'%','scope':'8题；未引入经过校准的拒绝阈值；与回答拒答能力分开看'},
    ]
    sources=[root/x/'results.json' for x in ('baseline','final','deep-before','deep-after','deep-final','notice-final','probe-before','probe-after','vector-comparison','artifacts','workflows','rag-final','ui')]
    usage_runs=[load(root/x/'results.json') for x in ('deep-before','deep-after','deep-final','notice-final','workflows')]
    report={'schema_version':1,'date':'2026-10-25','created_at':datetime.now(timezone(timedelta(hours=8))).isoformat(),
        'synthetic_only':True,'release_status':'Source changes tested; installer 1.0.16 has NOT been rebuilt for this evaluation',
        'metric_rows':metrics,'regression_before':{k:v for k,v in old.items() if k not in ('records','routes')},
        'regression_after':{k:v for k,v in new.items() if k not in ('records','routes')},
        'coverage_before':coverage(old_cov['files'].values()),'coverage_after':coverage(new_cov['files'].values()),
        'modules':modules,'files':files,'endpoint_body_entry':{'entered':sum(r['body_entered_in_regression'] is True for r in endpoints),'total':len(endpoints)},
        'protected_route_methods':len(protected),'cases':cases,'retrieval_before':{k:v for k,v in before['retrieval']['tool'].items() if k!='rows'},
        'retrieval_after':{k:v for k,v in after['retrieval']['tool'].items() if k!='rows'},
        'judge_before':judge_summary(before),'judge_after':judge_summary(after),'vector':vector,
        'system_probes':probe,'system_probe_baseline_failures':[r for r in probe_before['checks'] if not r['passed']],
        'artifacts':{k:v for k,v in artifacts.items() if k!='ppt_static_qa'},
        'ppt_static_qa':{k:v['summary'] for k,v in artifacts['ppt_static_qa'].items()},
        'workflows':{'passed':workflows['passed'],'total':workflows['total'],'checks':workflows['checks']},
        'native_agent_cases':after['agents'],'notice_after_iso_fix':notice['agents'],'desktop_native':native,'ui':ui,
        'episodic_before':rag_before['diagnostics']['episodic_at_4'],'episodic_after':rag_after['diagnostics']['episodic_at_4'],
        'model_usage_observed_this_turn':{key:sum(r['token_usage'].get(key,0) for r in usage_runs) for key in ('prompt_tokens','completion_tokens','total_tokens')},
        'model_responses_observed_this_turn':sum(len(r['usage']) for r in usage_runs),
        'baseline_probe_correction':'Resume DOCX baseline failure was an incomplete test fixture, not a confirmed application bug.',
        'manual_audit':[{'case':'q32','observation':'Answer claims eight projects but enumerates seven; the seven gold projects were all retrieved. Retrieval recall is not answer correctness.'},
            {'case':'judge_absence_statements','observation':'Judge included missing-record statements despite instructions to exclude them; do not interpret 1 minus the literal-evidence ratio as a hallucination rate.'}],
        'source_snapshot':{'base_commit':subprocess.check_output(['git','rev-parse','HEAD']).decode().strip(),
            'dirty':bool(subprocess.check_output(['git','status','--porcelain'])),
            'tested_source_sha256':{str(path).replace('\\','/'):hashlib.sha256(path.read_bytes()).hexdigest() for path in (
                Path('backend/memory/semantic.py'),Path('backend/memory/episodic.py'),Path('backend/memory/retriever.py'),
                Path('backend/persistence/vector_store.py'),Path('backend/llm/client.py'),Path('backend/conversation_agent.py'),
                Path('backend/api/importer.py'),Path('backend/todos.py'),Path('frontend/components/importer.js'))}},
        'limitations':['Single workstation, synthetic small corpus; improvements were developed after inspecting these cases, not an untouched holdout.',
            'Same-model answer judge is not independently calibrated; before includes 20 prior answers with a smaller output-token cap, so judge changes are descriptive, not a clean causal estimate.',
            'Three native runs repeat the same eight tasks in a shared synthetic account; not 24 independent user intents.',
            'Embedding benchmark uses real cached vectors; local P95 excludes network, generation and UI. Initial live embedding latency remains a separate measurement.',
            'Coverage is backend regression only; frontend, packaging, native subprocesses and vendored PPT QA have separate smoke evidence, not source coverage.',
            'No real OS reboot, upgrade installation, power-loss recovery, large concurrent multi-user load, long soak, independent security penetration test, or visual quality scoring.'],
        'provenance':{str(file).replace('\\','/'):hashlib.sha256(file.read_bytes()).hexdigest() for file in sources}}
    (out/'project-metrics-2026-10-25.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    write_csv(out/'project-metrics-2026-10-25.csv',metrics);write_csv(out/'module-coverage-2026-10-25.csv',modules)
    write_csv(out/'file-coverage-2026-10-25.csv',files);write_csv(out/'rag-cases-2026-10-25.csv',cases)
    write_csv(out/'endpoints-2026-10-25.csv',endpoints);write_csv(out/'tests-2026-10-25.csv',new['records'])
    html=Path(__file__).with_name('dashboard.html').read_text(encoding='utf-8')
    payload=json.dumps(report,ensure_ascii=False).replace('<','\\u003c')
    (out/'project-dashboard.html').write_text(html.replace('__EVALUATION_DATA__',payload),encoding='utf-8')
    print(json.dumps({'regression':report['regression_after']['tests'],'coverage':report['coverage_after'],
        'endpoint_body_entry':report['endpoint_body_entry'],'json_bytes':(out/'project-metrics-2026-10-25.json').stat().st_size},ensure_ascii=False))


if __name__=='__main__':main()

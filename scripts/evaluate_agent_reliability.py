"""Free isolated tool/policy/fault tests. Does not measure autonomous model planning."""
import argparse,asyncio,hashlib,html,importlib.util,json,os,subprocess,sys,tempfile,time
from pathlib import Path
from unittest.mock import AsyncMock,patch
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]


def frozen(name,path):
    spec=importlib.util.spec_from_file_location('backend._reference_'+name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


async def worker(args):
    sys.path.insert(0,str(ROOT))
    from backend import task_acceptance as acceptance,agent_documents,conversation_agent as agent,job_agent as jobs
    from backend.config import config
    from backend.runtime_paths import ROOT_DATA_DIR,account_scope
    from backend.grounded_facts import contradiction
    from backend.evaluation.reliability_cases import FACT_CASES,TASK_CASES
    assert ROOT_DATA_DIR.resolve().is_relative_to(ROOT/'build')
    baseline=ROOT/'build/evidence-round2-baseline/backend'
    old_acceptance=frozen('acceptance',baseline/'task_acceptance.py') if baseline.exists() else None
    old_documents=frozen('documents',baseline/'agent_documents.py') if baseline.exists() else None
    rows=[]
    def make_task(text):
        row={'id':uuid4().hex,'kind':'conversation','input':agent.AgentInput(text=text,permission='automatic').model_dump(),
             'status':'running','phase':'planning','created_at':jobs.stamp(),'updated_at':jobs.stamp(),'sources':{},
             'messages':[{'role':'user','content':text}],'events':[],'observations':[],'answers':[],'calls':0,
             'question':'','error':'','consecutive_errors':0,'pending':None,'draft':None,'files':[],'reply':'','skill_info':None}
        instance=config.instance();instance.maybe_reload();instance._settings.update(memory={'auto_semantic':False},embedding={})
        return row
    with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=RuntimeError('Offline evaluation prohibits model calls'))),patch.object(agent.llm_client,'embed',AsyncMock(return_value=(None,0))):
        for identity,quote,claim,expected in FACT_CASES:
            start=time.perf_counter();value=contradiction(quote,claim)
            rows.append({'id':identity,'group':'facts','quote':quote,'claim':claim,'expected_reject':expected,
                         'baseline_reject':False,'baseline_kind':'quote-only-check ablation',
                         'current_reject':value['status']=='blocked','review':value['review'],
                         'passed':(value['status']=='blocked')==expected,'ms':(time.perf_counter()-start)*1000})
        for case in TASK_CASES:
            values={}
            for label,module in [('baseline',old_acceptance),('current',acceptance)]:
                if module is None:continue
                with account_scope('offline-'+uuid4().hex):
                    task=make_task(case['request']);store=jobs.TaskStore();store.save(task);start=time.perf_counter()
                    for index in range(case['todos']):
                        parameters=agent.TOOLS.validate('create_todo',{'title':f'合成待办{index+1}'})
                        result=await agent.perform(store,task,'create_todo',parameters)
                        if label=='baseline':module.capture(task,'create_todo',parameters,result)
                    for index in range(case['docs']):
                        parameters=agent.TOOLS.validate('create_document',{'title':f'合成文档{index+1}','content':'合成正文'})
                        result=await agent.perform(store,task,'create_document',parameters)
                        if label=='baseline':module.capture(task,'create_document',parameters,result)
                    try:module.finish(task,'请查看结果',case['outcome']);accepted=True
                    except ValueError:accepted=False
                    values[label]={'accepted':accepted,'ms':(time.perf_counter()-start)*1000}
            rows.append({'id':case['id'],'group':'task-completeness','expected_complete':case['expected_complete'],
                         'passed':values['current']['accepted']==case['expected_complete'],**values})
        for extension in ('docx','md','txt'):
            values={}
            for label,module in [('baseline',old_documents),('current',agent_documents)]:
                if module is None:continue
                with account_scope('offline-'+uuid4().hex):
                    task=make_task('生成文档');jobs.TaskStore().save(task);start=time.perf_counter()
                    parameters={'title':'合成重试','content':'相同参数重试保持同一份文件','format':extension}
                    first=await module.create_document(task,parameters);second=await module.create_document(task,parameters)
                    count=len(list(agent.general_tools.workspace(task).glob('*.'+extension)))
                    values[label]={'file_count':count,'same_name':first['name']==second['name'],'ms':(time.perf_counter()-start)*1000}
            rows.append({'id':'retry-'+extension,'group':'duplicate-output','expected_file_count':1,
                         'passed':values['current']['file_count']==1,**values})
        class Crash(BaseException):pass
        for tool in ('create_document','create_todo','create_todos'):
            with account_scope('offline-'+uuid4().hex):
                task=make_task('生成Word文档' if tool=='create_document' else '创建待办');store=jobs.TaskStore();store.save(task)
                raw={'title':'故障样例','content':'合成正文'} if tool=='create_document' else {'title':'故障样例'} if tool=='create_todo' else {'items':[{'title':'报名'},{'title':'参会'}]}
                parameters=agent.TOOLS.validate(tool,raw);execute=agent.execute;start=time.perf_counter()
                async def crash(*values):await execute(*values);raise Crash()
                with patch.object(agent,'execute',crash):
                    try:await agent.perform(store,task,tool,parameters)
                    except Crash:pass
                finish=json.dumps({'tool':'finish','reason':'合成离线恢复检查','arguments':{'outcome':'delivered'},'message':'结果已保存'},ensure_ascii=False)
                with patch.object(agent.llm_client,'chat',AsyncMock(return_value=finish)):
                    await agent.run(store,task['id'])
                restored=store.get(task['id']);count=len(list(agent.general_tools.workspace(task).glob('*.docx'))) if tool=='create_document' else len(agent.todo_store.list('all'))
                expected_count=2 if tool=='create_todos' else 1
                rows.append({'id':'crash-'+tool,'group':'recovery','status':restored['status'],'actual_count':count,
                             'expected_count':expected_count,'passed':restored['status']=='completed' and count==expected_count,
                             'scripted_model_responses':1,'paid_model_calls':0,'ms':(time.perf_counter()-start)*1000})
        with account_scope('offline-'+uuid4().hex):
            from backend.api.attachments import save_upload
            task=make_task('读取通知.txt，创建两项待办，再生成Word文档“合成安排”。')
            attachment=save_upload('通知.txt',None,'报名截止2026年12月10日18:00，讲座开始2026年12月12日14:00。'.encode())
            task['input']['attachments']=[attachment];store=jobs.TaskStore();store.save(task);start=time.perf_counter()
            steps=[('plan_task',{'items':[{'kind':'read','user_quote':'读取通知.txt','filename':'通知.txt'},
                    {'kind':'todo','user_quote':'创建两项待办','count':2},{'kind':'document','user_quote':'生成Word文档“合成安排”','title':'合成安排','format':'docx'}]}),
                   ('read_attachment',{'file_id':attachment['file_id'],'offset':0}),
                   ('create_todo',{'title':'报名','due_at':'2026-12-10T18:00'}),
                   ('create_document',{'title':'合成安排','content':'报名及参会安排','format':'docx'}),
                   ('finish',{'outcome':'delivered'}),('create_todo',{'title':'参加讲座','due_at':'2026-12-12T14:00'}),
                   ('finish',{'outcome':'delivered'})]
            outputs=[json.dumps({'tool':tool,'reason':'合成离线决策','arguments':parameters,'message':'结果请查看' if tool=='finish' else ''},ensure_ascii=False) for tool,parameters in steps]
            with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=outputs)):
                await agent.run(store,task['id'])
            saved=store.get(task['id']);premature=any(o['tool']=='validation' and o['result'].get('code')=='WORKFLOW_INCOMPLETE' for o in saved['observations'])
            rows.append({'id':'planned-combined-repair','group':'scripted-agent','status':saved['status'],'premature_finish_rejected':premature,
                         'checklist':saved.get('acceptance',{}).get('plan'),'tools':[o['tool'] for o in saved['observations']],
                         'passed':saved['status']=='completed' and premature and len(agent.todo_store.list('all'))==2 and saved['acceptance']['plan']['pending']==0,
                         'scripted_model_responses':len(outputs),'paid_model_calls':0,'ms':(time.perf_counter()-start)*1000})
    bad=[r for r in rows if r['group']=='facts' and r['expected_reject']];good=[r for r in rows if r['group']=='facts' and not r['expected_reject']]
    incomplete=[r for r in rows if r['group']=='task-completeness' and not r['expected_complete']]
    duplicates=[r for r in rows if r['group']=='duplicate-output'];recoveries=[r for r in rows if r['group']=='recovery']
    ratio=lambda rows,key:sum(key(r) for r in rows)/len(rows) if rows else None
    result={'version':1,'paid_model_calls':0,'dataset_sha256':hashlib.sha256(json.dumps([FACT_CASES,TASK_CASES],ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
            'rows':rows,'summary':{'passed':sum(r['passed'] for r in rows),'total':len(rows),
            'direct_contradiction_recall':ratio(bad,lambda r:r['current_reject']),
            'direct_contradiction_false_rejection_rate':ratio(good,lambda r:r['current_reject']),
            'incomplete_task_acceptance_rate':ratio(incomplete,lambda r:r['current']['accepted']),
            'identical_retry_duplicate_rate':ratio(duplicates,lambda r:r['current']['file_count']>1),
            'fault_recovery_success_rate':ratio(recoveries,lambda r:r['passed']),
            'scripted_agent_success_rate':ratio([r for r in rows if r['group']=='scripted-agent'],lambda r:r['passed'])},
            'baseline_components_available':old_acceptance is not None,
            'baseline_metrics':{'incomplete_task_acceptance_rate':ratio(incomplete,lambda r:r.get('baseline',{}).get('accepted',False)) if old_acceptance else None,
                                'identical_retry_duplicate_rate':ratio(duplicates,lambda r:r.get('baseline',{}).get('file_count',0)>1) if old_documents else None},
            'limits':['Offline actual tools/storage and deterministic scripted planner; no paid calls or autonomous LLM quality score.',
                      'Fact baseline is quote-only-check ablation, not a rerun of historical model answers.',
                      'Optional historical acceptance/document components are loaded from the preserved phase-one source snapshot; current storage/tools are used for both.',
                      'Direct anchors and explicit same-object negation only; entity and condition relationships remain review items.',
                      'Counts are small synthetic examples; timing measures local tools/policy, not end-to-end model latency.']}
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    esc=lambda v:html.escape(str(v))
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>第三轮离线可靠性评测</title><style>body{font:16px/1.7 system-ui,"Microsoft YaHei";max-width:1080px;margin:30px auto;padding:0 20px;background:#f6f7fb;color:#27334b}article,details{background:white;border:1px solid #d6deeb;border-radius:12px;margin:14px 0;padding:18px}pre{font:14px/1.6 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere}summary{cursor:pointer;font-weight:650}input{box-sizing:border-box;padding:12px;width:100%;font:inherit}a{color:#2258a1}</style><main><h1>第三轮：任务完整性、重试恢复与事实检查</h1><p>2026-12-03 · 免费离线 · 真实工具/存储 · 脚本模拟模型决策</p>'''
    page+=f'<article><strong>{result["summary"]["passed"]}/{len(rows)}项符合预期；付费接口调用0次。</strong><p>这些指标测的是程序守卫、实际落盘与故障恢复，不是模型自主规划或真实回答准确率。</p><pre>{esc(json.dumps(result["summary"],ensure_ascii=False,indent=2))}</pre><p>旧组件对照：漏项放行率 {result["baseline_metrics"]["incomplete_task_acceptance_rate"]}，相同参数重试副本率 {result["baseline_metrics"]["identical_retry_duplicate_rate"]}。事实检查对照为关闭规则的消融，不是历史模型重跑。</p></article><p><a href="report.json">完整JSON与逐题结果</a></p><label>筛选场景<input id="filter" placeholder="如 recovery、facts、planned"></label>'
    for row in rows:page+=f'<details data-case="{esc(row["id"]+" "+row["group"])}"><summary>{esc(row["id"])} · {esc(row["group"])} · {"符合预期" if row["passed"] else "失败"}</summary><pre>{esc(json.dumps(row,ensure_ascii=False,indent=2))}</pre></details>'
    page+='<article><h3>范围与限制</h3><ul>'+''.join('<li>'+esc(v)+'</li>' for v in result['limits'])+'</ul></article></main><script>document.querySelector("#filter").oninput=e=>{for(const row of document.querySelectorAll("[data-case]"))row.hidden=!row.dataset.case.includes(e.target.value.trim().toLowerCase())}</script></html>'
    (args.output/'dashboard.html').write_text(page,encoding='utf-8')
    print(json.dumps(result['summary']),flush=True)
    if args.check and not all(r['passed'] for r in rows):raise SystemExit(1)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--worker',action='store_true');p.add_argument('--check',action='store_true')
    p.add_argument('--output',type=Path,default=ROOT/'docs/evaluation/reliability-round3');args=p.parse_args()
    if args.worker:asyncio.run(worker(args));return
    with tempfile.TemporaryDirectory(prefix='reliability-eval-',dir=ROOT/'build') as folder:
        env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
        command=[sys.executable,str(Path(__file__).resolve()),'--worker','--output',str(args.output.resolve())]
        if args.check:command.append('--check')
        subprocess.run(command,cwd=ROOT,env=env,check=True,timeout=300)


if __name__=='__main__':main()

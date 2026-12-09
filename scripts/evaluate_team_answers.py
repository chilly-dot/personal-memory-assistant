"""Budgeted REAL production Agent evaluation with synthetic data only; opt-in live."""
import argparse
import asyncio
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def credentials(path):
    from backend.secret_protection import transform
    if path is None:
        roots=[ROOT/'backend/data',Path.home()/'AppData/Local/PersonalMemory/data']
        candidates=[]
        for root in roots:
            for p in [root/'settings.json',*root.glob('profiles/*/settings.json')]:
                if p.is_file() and json.loads(p.read_text(encoding='utf-8')).get('llm',{}).get('api_key'):candidates.append(p)
        if len(candidates)!=1:raise ValueError('Specify a single existing settings file; no credentials are printed')
        path=candidates[0]
    cfg=transform(json.loads(path.read_text(encoding='utf-8')),decrypt=True).get('llm',{})
    parsed=urlsplit(cfg.get('base_url',''))
    if parsed.scheme!='https' or parsed.netloc!='api.deepseek.com' or parsed.path.rstrip('/') not in ('','/v1'):
        raise ValueError('Verified direct DeepSeek endpoint required for the fixed price budget')
    if not cfg.get('api_key'):raise ValueError('Configured API key required')
    return {**cfg,'model':'deepseek-flash'}


async def worker(args):
    logging.getLogger('httpx').setLevel(logging.WARNING)
    from backend import accounts,collaboration as teams,conversation_agent as agent,job_agent as jobs
    from backend.config import config
    from backend.runtime_paths import ROOT_DATA_DIR,account_scope
    from backend.evaluation.team_answers import dataset,score_answer,summarize
    from backend.evaluation.model_budget import Ledger,EvaluationBudgetExceeded
    from backend.llm import client as llm_module
    if not ROOT_DATA_DIR.resolve().is_relative_to(ROOT/'build'):raise RuntimeError('Disposable data required')
    cfg=credentials(args.settings_file) if args.live else None
    docs,cases=dataset()
    if args.limit:cases=cases[:args.limit]
    args.output.mkdir(parents=True,exist_ok=True)
    account=accounts.register('Synthetic answer evaluator','synthetic-answer-password')
    ledger=Ledger(args.ledger,args.budget_cny) if args.live else None
    digest=lambda p:hashlib.sha256(p.read_bytes().replace(b'\r\n',b'\n')).hexdigest()
    report={'label':args.label,'live':args.live,'model':'deepseek-flash','thinking':'disabled','max_output_tokens':1500,
        'dataset_sha256':hashlib.sha256(json.dumps(dataset(),ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
        'source_sha256':{p:digest(ROOT/p) for p in ('backend/conversation_agent.py','backend/llm/prompts.py','backend/collaboration.py','backend/team_semantic.py',
           'backend/evaluation/team_answers.py','backend/evaluation/model_budget.py','scripts/evaluate_team_answers.py')},
        'paid_model_calls':args.live,'real_user_data_used':False,'cases':len(cases),'rows':[],
        'limits':['Actual production Agent planner/tools/finish; thinking disabled and output capped for this evaluation.',
                  'Synthetic non-blinded labels; deterministic metrics do not establish full semantic faithfulness.',
                  'API failures/unfinished tasks remain in denominators; no automatic model retries.']}
    def save():
        report['budget']=ledger.summary() if ledger else {'requests':0,'cap_cny':args.budget_cny}
        if args.live:report['summary']=summarize(cases,report['rows'])
        (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    with account_scope(account['id']):
        instance=config.instance();instance.maybe_reload()
        instance._settings.update(agent={'max_steps':6,'timeout_seconds':180},memory={'auto_semantic':False},
            ai_controls={'max_requests':6,'max_tokens':500000,'max_cost':8,'input_price':2,'output_price':8})
        if cfg:instance._settings['llm']=cfg  # RAM only, never save a user's credential into fixture files.
        space=teams.create_org('Synthetic live answer evaluation')['space_id'];mapping={}
        for start in range(0,len(docs),100):
            with teams.transaction() as db:
                @contextmanager
                def fixture_transaction():yield db
                with patch.object(teams,'transaction',fixture_transaction):
                    for doc in docs[start:start+100]:mapping[doc['id']]=teams.save_document(space,doc['title'],doc['body'])['id']
        original=llm_module.post_model_json
        async def protected(url,*,headers,json,timeout):
            if not args.live:raise RuntimeError('Live calls disabled')
            if url not in ('https://api.deepseek.com/chat/completions','https://api.deepseek.com/v1/chat/completions'):raise ValueError('Unexpected model endpoint')
            json={**json,'model':'deepseek-flash','thinking':{'type':'disabled'},'max_tokens':min(json.get('max_tokens',1500),1500)}
            ticket=ledger.reserve(json)
            response=None
            try:
                response=await original(url,headers=headers,json=json,timeout=min(timeout,90))
                return response
            finally:
                usage=None
                if response is not None:
                    try:usage=response.json().get('usage')
                    except (ValueError,AttributeError):pass
                ledger.settle(ticket,usage)
        report['budget_at_start']=ledger.summary() if ledger else {'requests':0}
        save()
        for case in cases:
            if not args.live:
                report['rows'].append({'id':case['id'],'kind':case['kind'],'query':case['query'],'planned_only':True});continue
            before=ledger.summary();start=time.perf_counter()
            with patch.object(agent,'launch'):task=await agent.create({'text':case['query'],'team_space':space,'permission':'automatic'})
            task['status']='running';store=jobs.TaskStore();store.save(task)
            with patch.object(llm_module,'post_model_json',protected):await agent.run(store,task['id'])
            task=store.get(task['id'])
            report['rows'].append({'id':case['id'],'kind':case['kind'],'partition':case['partition'],'query':case['query'],
                'required_facts':case['facts'],'gold_logical_ids':list(case['grades']),'reply':task.get('reply',''),
                'status':task['status'],'error':task.get('error',''),'ms':round((time.perf_counter()-start)*1000,3),
                'metrics':score_answer(case,task,mapping),'quality':task.get('quality',{}),
                'sources':task.get('memory_sources',{}),'tools':[o['tool'] for o in task.get('observations',[])],
                'requests':ledger.summary()['requests']-before['requests']})
            print(json.dumps({'id':case['id'],'status':task['status'],'metrics':report['rows'][-1]['metrics']},ensure_ascii=True),flush=True)
            save()
            if task['status'] in ('failed','paused') or ledger.summary()['uncertain_requests']:
                report['stopped_early']=True;break
        report['completed_cases']=len(report['rows'])
        if any(digest(ROOT/p)!=value for p,value in report['source_sha256'].items()):
            report['invalid_sources_changed']=True;save();raise RuntimeError('Sources changed during live evaluation')
        save()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true');parser.add_argument('--worker',action='store_true')
    parser.add_argument('--settings-file',type=Path);parser.add_argument('--budget-cny',type=float,default=8)
    parser.add_argument('--ledger',type=Path,default=Path('build/team-answer-budget.sqlite3'))
    parser.add_argument('--limit',type=int);parser.add_argument('--label',default='current')
    parser.add_argument('--output',type=Path,default=Path('build/team-answers'));args=parser.parse_args()
    args.output=args.output.resolve();args.ledger=args.ledger.resolve()
    if not args.output.is_relative_to(ROOT/'build') or not args.ledger.is_relative_to(ROOT/'build'):parser.error('Fixture outputs and ledger must stay in build/')
    if not 0<args.budget_cny<=8 or args.limit is not None and not 1<=args.limit<=26:parser.error('Budget<=8 and limit1..26 required')
    if args.worker:return asyncio.run(worker(args))
    with tempfile.TemporaryDirectory(prefix='answers-',dir=ROOT/'build') as home:
        env={**os.environ,'PM_DATA_DIR':str(Path(home)/'data'),'PM_APP_HOME':home,'PM_SKILLS_DIR':str(Path(home)/'skills'),
             'PM_SERVER_MODE':'1','PM_TEAM_SEMANTIC':'auto'}
        cmd=[sys.executable,str(Path(__file__).resolve()),'--worker','--output',str(args.output),'--label',args.label,
             '--budget-cny',str(args.budget_cny),'--ledger',str(args.ledger)]
        if args.live:cmd.append('--live')
        if args.limit:cmd+=['--limit',str(args.limit)]
        if args.settings_file:cmd+=['--settings-file',str(args.settings_file.resolve())]
        subprocess.run(cmd,cwd=ROOT,env=env,check=True,timeout=3600)


if __name__=='__main__':main()

"""Actual suggestion service, isolated synthetic sources and one shared <=8 CNY live ledger."""
import argparse,asyncio,csv,hashlib,json,os,subprocess,sys,tempfile,time
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]


def seed(service,case,now):
    from backend.memory.schema import MemoryItem
    from backend.proactive import milliseconds
    from backend.todos import TodoInput
    def memory(identity,text,days,meta,event_time=None,category='project'):
        at=milliseconds(now-timedelta(days=days))
        return MemoryItem(id=identity,memory_type='semantic',storage_tier='long',text=text,metadata=meta,category=category,event_time=event_time,created_at=at,updated_at=at).model_dump()
    rows=[memory('noise-'+str(i),'整理历史菜谱资料 '+str(i),60,{'topic':'菜谱'}) for i in range(40)]
    if case.get('memory'):
        rows.append(memory('primary',case['memory'],case.get('days',1),{'topic':case.get('topic','当前事项'),**case.get('meta',{})},case.get('event_time'),case.get('category','project')))
    if case.get('history'):
        rows.append(memory('history',case['history'],100,{'topic':case.get('history_topic','过去事项')}))
    service.db.replace('semantic.long',rows)
    if case.get('message'):
        at=milliseconds(now-timedelta(hours=case.get('hours',0)))
        m=MemoryItem(id='message',memory_type='working',storage_tier='short',text=case['message'],metadata={'role':case.get('role','user')},created_at=at,updated_at=at)
        service.db.replace('working.short',[m.model_dump()])
    if case.get('todo'):
        item=service.todos.create(TodoInput(**case['todo']))
        if case.get('completed'):service.todos.complete(item.id)
    if case.get('settings'):service.configure(case['settings'])


async def worker(args):
    sys.path.insert(0,str(ROOT))
    from backend.proactive import SuggestionService
    from backend.evaluation.proactive_cases import dataset
    from backend.runtime_paths import ROOT_DATA_DIR,account_scope
    from backend import accounts
    from backend.config import config
    from backend.evaluation.model_budget import Ledger
    from backend.llm import client
    from evaluate_team_answers import credentials
    assert ROOT_DATA_DIR.resolve().is_relative_to(ROOT/'build')
    now=datetime.fromisoformat('2026-12-04T10:00:00+08:00');cases=dataset(1 if args.live else 3)
    cfg=credentials(args.settings_file) if args.live else {}
    ledger=Ledger(args.ledger,args.budget_cny) if args.live else None
    start_usage=ledger.summary() if ledger else None
    args.output.mkdir(parents=True,exist_ok=False)
    report={'live':args.live,'model':'deepseek-flash' if args.live else None,'cases':len(cases),'rows':[],
            'synthetic_only':True,'dataset_sha256':hashlib.sha256(json.dumps(cases,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
            'source_sha256':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in ('backend/proactive.py','backend/evaluation/proactive_cases.py','backend/llm/client.py')},
            'price_checked':'2026-12-04','price_source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/',
            'limits':['Human-defined relevance and source expectations, not a semantic judge of free-form advice.',
                      'Model selects existing evidence-bound candidates; generated text is not accepted.',
                      'Offline variants are correlated; these are diagnostic cases, not independent blind samples.',
                      'Empty/disabled cases correctly make no model request; do not treat all cases as live model calls.']}
    def save():
        rows=report['rows'];positives=sum(c['kind'] is not None for c in cases);negatives=len(cases)-positives
        good=sum(r['passed'] for r in rows)
        report['summary']={'executed':len(rows),'passed':good,'case_accuracy':good/len(cases),
                           'positive_cases':positives,'negative_cases':negatives,
                           'useful_case_recall':sum(r['passed'] and r['expected_kind'] is not None for r in rows)/positives,
                           'false_positive_cases':sum(r['card_count']>0 and r['expected_kind'] is None for r in rows),
                           'wrong_source_cards':sum(r['wrong_sources'] for r in rows),
                           'unexpected_data_writes':sum(r['unexpected_writes'] for r in rows),
                           'history_mismatches':sum(not r['history_correct'] for r in rows),
                           'model_selected_cases':sum(r.get('mode')=='model' for r in rows),
                           'model_fallback_cases':sum(r.get('mode')=='local_after_model_error' for r in rows)}
        if ledger:
            report['budget']=ledger.summary()
            report['run_usage']={k:round(report['budget'][k]-start_usage[k],8) for k in ('requests','conservative_cost_cny','prompt_tokens','completion_tokens')}
        (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    original=client.post_model_json
    async def protected(url,*,headers,json,timeout):
        if ledger.summary()['uncertain_requests']:raise RuntimeError('Unknown usage: evaluation stopped')
        if url not in ('https://api.deepseek.com/v1/chat/completions','https://api.deepseek.com/chat/completions'):raise ValueError('Unexpected endpoint')
        json={**json,'model':'deepseek-flash','thinking':{'type':'disabled'},'max_tokens':min(json.get('max_tokens',900),900)}
        ticket=ledger.reserve(json);response=None
        try:
            response=await original(url,headers=headers,json=json,timeout=min(timeout,40));return response
        finally:
            usage=None
            if response is not None:
                try:usage=response.json().get('usage')
                except (ValueError,AttributeError):pass
            ledger.settle(ticket,usage)
    save()
    for index,case in enumerate(cases):
        if ledger and ledger.summary()['uncertain_requests']:break
        account=accounts.register('Synthetic suggestions '+str(index),'synthetic-evaluation-password')
        with account_scope(account['id']):
            instance=config.instance();instance.maybe_reload()
            instance._settings.update(llm=cfg,embedding={},memory={'auto_semantic':False},ai_controls={'max_requests':3,'max_tokens':60000,'input_price':2,'output_price':8})
            service=SuggestionService();begin=time.perf_counter()
            with patch('backend.todos.local_now',return_value=now),patch('backend.proactive.local_now',return_value=now):
                seed(service,case,now);before=service.db.read('todos')
                with patch.object(client,'post_model_json',side_effect=protected) if args.live else patch('backend.config.Config.get_llm_cfg',return_value={}):
                    data=await service.check(now)
                after=service.db.read('todos');cards=data['items'];sources=service.sources(now)
            wrong=sum(not service.current(c,sources) or any(s['record_id'].startswith('noise-') for s in c['evidence']) for c in cards)
            expected=case['kind'];matches=bool(cards) and all(c['kind']==expected for c in cards) if expected else not cards
            history=all(any(s['record_id']=='history' for s in c['evidence'])==case['expected_history'] for c in cards) if 'expected_history' in case and cards else 'expected_history' not in case or not expected
            mode=cards[0]['mode'] if cards else data['status']
            # A network failure followed by local text is not a successful live model test.
            live_ok=not args.live or expected is None or mode=='model'
            row={'id':case['id'],'expected_kind':expected,'card_count':len(cards),'mode':mode,'wrong_sources':wrong,
                 'history_correct':history,'unexpected_writes':before!=after,'passed':bool(matches and history and not wrong and before==after and live_ok),
                 'ms':round((time.perf_counter()-begin)*1000,3),'items':cards}
            report['rows'].append(row);save();print(json.dumps({k:v for k,v in row.items() if k!='items'},ensure_ascii=True),flush=True)
    save()
    with (args.output/'cases.csv').open('w',encoding='utf-8-sig',newline='') as out:
        keys=[k for k in report['rows'][0] if k!='items'];writer=csv.DictWriter(out,fieldnames=keys,extrasaction='ignore');writer.writeheader();writer.writerows(report['rows'])
    if args.check and report['summary']['passed']!=len(cases):raise SystemExit('Suggestion corpus failed; see report.json')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--live',action='store_true');p.add_argument('--settings-file',type=Path);p.add_argument('--ledger',type=Path,default=ROOT/'build/proactive-evaluation/model-budget.sqlite3');p.add_argument('--budget-cny',type=float,default=8);p.add_argument('--worker',action='store_true');p.add_argument('--check',action='store_true');args=p.parse_args()
    if args.worker:asyncio.run(worker(args));return
    if args.output.exists():raise SystemExit('Choose a fresh output directory; previous evidence is preserved')
    with tempfile.TemporaryDirectory(prefix='proactive-eval-',dir=ROOT/'build') as folder:
        env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_APP_HOME':folder,'PM_SKILLS_DIR':str(Path(folder)/'skills'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
        cmd=[sys.executable,str(Path(__file__).resolve()),'--worker','--output',str(args.output.resolve()),'--ledger',str(args.ledger.resolve()),'--budget-cny',str(args.budget_cny)]
        if args.live:cmd.append('--live')
        if args.check:cmd.append('--check')
        if args.settings_file:cmd+=['--settings-file',str(args.settings_file.resolve())]
        subprocess.run(cmd,cwd=ROOT,env=env,check=True,timeout=1800)


if __name__=='__main__':main()

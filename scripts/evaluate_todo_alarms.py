"""Frozen synthetic corpus, actual storage/scheduler, independent labelled oracle."""
import argparse,collections,csv,hashlib,json,math,os,statistics,subprocess,sys,tempfile,time
from datetime import datetime,timedelta
from pathlib import Path
from uuid import NAMESPACE_URL,uuid5
ROOT=Path(__file__).resolve().parents[1]

def worker(args):
    sys.path.insert(0,str(ROOT))
    from backend.evaluation.todo_alarm_cases import dataset
    from backend.todos import TodoInput,TodoItem,TodoPatch,TodoStore,TodoTimePoint
    from backend.todo_alarms import AlarmStore
    from backend.todo_intelligence import enrich
    from concurrent.futures import ThreadPoolExecutor
    data=dataset();now=datetime.fromisoformat(data['clock']);home=Path(os.environ['PM_DATA_DIR']).resolve()
    assert home.is_relative_to(ROOT/'build')
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=True)
    frozen=json.dumps(data,sort_keys=True,ensure_ascii=False,indent=2)
    (output/'dataset.json').write_text(frozen,encoding='utf-8')
    priority_store=TodoStore(home/'priority'/'todos.json');priority=[]
    cases=data['priority']
    for offset in range(0,len(cases),12):
        part=cases[offset:offset+12]
        rows=priority_store.create_many([TodoInput(title=c['title']+' [合成 '+c['id']+']',notes=c['notes'],priority_mode='auto') for c in part],source_id='synthetic-priority-'+str(offset))
        for case,item in zip(part,rows):priority.append({**case,'actual':item.priority,'correct':item.priority==case['expected'],'origin':item.priority_origin})
    extraction=[];extract_store=TodoStore(home/'extraction'/'todos.json')
    for case in data['extraction']:
        item=extract_store.create(TodoInput(title='[合成]资料事项 '+case['id'],notes=case['notes'],time_points=case.get('provided',[])))
        actual=sorted({p.at for p in item.time_points});expected=sorted(set(case['times']))
        warnings=getattr(item,'time_warnings',[])
        extraction.append({**case,'actual':actual,'warnings':warnings,'correct':actual==expected and (not case.get('warning') or bool(warnings))})
    store=TodoStore(home/'alarms'/'todos.json');alarms=AlarmStore(home/'alarms',store)
    seeded=[];profiles={};expected=collections.Counter();expected_labels={};delete=[];complete=[]
    for case in data['alarms']:
        for replica in range(data['replicas_per_alarm_profile']):
            identity=uuid5(NAMESPACE_URL,'synthetic-todo-alarm:'+case['id']+':'+str(replica)).hex
            item=TodoItem(id=identity,title='[合成]时钟场景 '+case['id']+' '+str(replica),priority=case['priority'],priority_mode='manual',due_at=case['due_at'],time_points=case.get('points',[]),repeat=case.get('repeat','none'),anchor_day=case.get('anchor_day'),alarm_enabled=case.get('alarm_enabled',True))
            enrich(item);seeded.append(item.model_dump(mode='json'));profiles[identity]=case['id']
            if case.get('deleted'):delete.append(identity)
            if case.get('status')=='completed':complete.append(identity)
            for event in case['expected']:
                key=(identity,event['at'],event['scheduled_at']);expected[key]+=1;expected_labels[key]=set(event['labels'])
    store.database.replace('todos',seeded)
    for identity in complete:store.complete(identity)
    for identity in delete:store.delete(identity)
    before={item.id:item.status for item in store.list('all')}
    samples=[]
    for _ in range(12):
        start=time.perf_counter();alarms.poll(now=now);samples.append((time.perf_counter()-start)*1000)
    actual=collections.Counter();events=[];pages=0;label_errors=[]
    while pages<100:
        snap=alarms.poll(now=now)
        if not snap['items']:break
        pages+=1
        for event in snap['items']:
            key=(event['todo_id'],event['at'],event['scheduled_at']);actual[key]+=1
            if not expected_labels.get(key,set()).issubset(set(event['label'].split(' / '))):label_errors.append(event['id'])
            events.append({**event,'profile':profiles[event['todo_id']]})
        alarms.acknowledge([e['id'] for e in snap['items']],now=now)
    missing=list((expected-actual).elements());unexpected=list((actual-expected).elements())
    lifecycle=[]
    def check(name,func):
        try:func();lifecycle.append({'name':name,'passed':True})
        except Exception as exc:lifecycle.append({'name':name,'passed':False,'error':str(exc)[:300]})
    def expect(value,message):
        if not value:raise AssertionError(message)
    after={item.id:item.status for item in store.list('all')}
    check('分页确认不完成任何待办',lambda:expect(before==after,'completion state changed'))
    check('重新加载存储不重复弹出已确认阶段',lambda:expect(AlarmStore(home/'alarms',TodoStore(home/'alarms'/'todos.json')).poll(now=now)['total']==0,'acknowledgement did not survive reload'))
    for level in ('critical','high','normal','low'):
        def sound_case(level=level):
            sub=home/('sound-'+level);todos=TodoStore(sub/'todos.json');clock=AlarmStore(sub,todos)
            todos.create(TodoInput(title='[合成]声音节流',priority=level,priority_mode='manual',due_at='2026-12-03T10:00'))
            expect(clock.poll(audible=True,now=now)['should_ring'],'first sound missing')
            expect(not clock.poll(audible=True,now=now)['should_ring'],'duplicate client sound')
            delay=300 if level=='critical' else 900 if level=='high' else 3600
            expect(not clock.poll(audible=True,now=now+timedelta(seconds=delay-1))['should_ring'],'sound repeated early')
            expect(clock.poll(audible=True,now=now+timedelta(seconds=delay))['should_ring']==(level in ('critical','high')),'wrong repeat policy')
        check('声音策略-'+level,sound_case)
    def concurrent():
        sub=home/'concurrent';todos=TodoStore(sub/'todos.json');clock=AlarmStore(sub,todos)
        todos.create(TodoInput(title='[合成]考试',due_at='2026-12-03T10:00'))
        with ThreadPoolExecutor(max_workers=8) as pool:rows=list(pool.map(lambda _:clock.poll(audible=True,now=now),range(8)))
        expect(sum(r['should_ring'] for r in rows)==1,'multiple simultaneous sounds')
    check('八窗口并发仅一个响铃租约',concurrent)
    def changes():
        sub=home/'changes';todos=TodoStore(sub/'todos.json');clock=AlarmStore(sub,todos)
        item=todos.create(TodoInput(title='[合成]考试报名',due_at='2026-12-10T10:00'))
        event=clock.poll(now=now)['items'][0];todos.update(item.id,TodoPatch(due_at='2026-12-20T10:00'))
        expect(clock.poll(now=now)['total']==0,'old date still rings')
        try:clock.acknowledge([event['id']],now=now)
        except ValueError:pass
        else:raise AssertionError('stale acknowledgement accepted')
        todos.update(item.id,TodoPatch(due_at='2026-12-03T10:00'));todos.complete(item.id)
        expect(clock.poll(now=now)['total']==0,'completed item still rings')
    check('改期拒绝旧确认且完成后取消提醒',changes)
    def account_isolation():
        sub=home/'owner-a';todos=TodoStore(sub/'todos.json');clock=AlarmStore(sub,todos)
        todos.create(TodoInput(title='[合成]考试报名',due_at='2026-12-03T10:00'));event=clock.poll(now=now)['items'][0]
        other=home/'owner-b';foreign=AlarmStore(other,TodoStore(other/'todos.json'))
        expect(foreign.poll(now=now)['total']==0,'foreign alarms visible')
        try:foreign.acknowledge([event['id']],now=now)
        except ValueError:return
        raise AssertionError('foreign acknowledgement accepted')
    check('账号隔离',account_isolation)
    classes=('critical','high','normal','low');per_class={}
    for label in classes:
        tp=sum(c['expected']==label and c['actual']==label for c in priority);fp=sum(c['expected']!=label and c['actual']==label for c in priority);fn=sum(c['expected']==label and c['actual']!=label for c in priority)
        per_class[label]={'precision':tp/(tp+fp) if tp+fp else 0,'recall':tp/(tp+fn) if tp+fn else 0,'f1':2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0}
    tp=sum(len(set(c['times'])&set(c['actual'])) for c in extraction);fp=sum(len(set(c['actual'])-set(c['times'])) for c in extraction);fn=sum(len(set(c['times'])-set(c['actual'])) for c in extraction)
    alarm_rows=[]
    for profile in data['alarms']:
        identities={k for k,v in profiles.items() if v==profile['id']}
        bad=[key for key in missing+unexpected if key[0] in identities]
        alarm_rows.append({'id':profile['id'],'correct':not bad,'missing':sum(key[0] in identities for key in missing),'unexpected':sum(key[0] in identities for key in unexpected)})
    report={'dataset_sha256':hashlib.sha256(frozen.encode()).hexdigest(),'source_sha256':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in ('backend/todo_intelligence.py','backend/todo_alarms.py','backend/todos.py')},'label':args.label,'synthetic_only':True,'paid_calls':0,
      'priority':{'cases':len(priority),'base_families':len(data['priority'])//5,'accuracy':sum(c['correct'] for c in priority)/len(priority),'macro_f1':statistics.mean(p['f1'] for p in per_class.values()),'per_class':per_class},
      'extraction':{'cases':len(extraction),'exact_case_accuracy':sum(c['correct'] for c in extraction)/len(extraction),'precision':tp/(tp+fp) if tp+fp else 1,'recall':tp/(tp+fn) if tp+fn else 1,'tp':tp,'fp':fp,'fn':fn},
      'alarms':{'generated_records':len(seeded),'stored_records':len(before),'profiles':len(alarm_rows),'profiles_passed':sum(r['correct'] for r in alarm_rows),'expected_events':sum(expected.values()),'actual_events':sum(actual.values()),'missed_events':len(missing),'unexpected_events':len(unexpected),'label_errors':len(label_errors),'pages':pages},
      'lifecycle':lifecycle,'performance':{'runs':len(samples),'p50_ms':statistics.median(samples),'p95_ms':sorted(samples)[math.ceil(.95*len(samples))-1]},'limits':data['notes']+['This offline priority score is the rule fallback, not model semantic accuracy.','Logical sound leases are tested; no hardware sound/sleep resume claim.']}
    for name,value in (('report',report),('priority',priority),('extraction',extraction),('alarm-profiles',alarm_rows),('alarm-events',events),('alarm-missing',missing),('alarm-unexpected',unexpected)):(output/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    with (output/'priority.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(priority[0]));writer.writeheader();writer.writerows(priority)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if args.check and (report['priority']['accuracy']!=1 or report['extraction']['exact_case_accuracy']!=1
                      or report['alarms']['missed_events'] or report['alarms']['unexpected_events']
                      or report['alarms']['label_errors'] or not all(row['passed'] for row in lifecycle)):
        raise SystemExit('Frozen alarm regression corpus failed; inspect report.json')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--label',default='current');p.add_argument('--worker',action='store_true');p.add_argument('--check',action='store_true');args=p.parse_args()
    if args.worker:worker(args);return
    if args.output.exists():raise SystemExit('Use a new output directory; evaluation evidence is not overwritten')
    with tempfile.TemporaryDirectory(prefix='alarm-corpus-',dir=ROOT/'build') as folder:
        env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_APP_HOME':folder,'PM_SKILLS_DIR':str(Path(folder)/'skills'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
        cmd=[sys.executable,str(Path(__file__).resolve()),'--worker','--output',str(args.output.resolve()),'--label',args.label]
        if args.check:cmd.append('--check')
        subprocess.run(cmd,cwd=ROOT,env=env,check=True,timeout=600)
if __name__=='__main__':main()

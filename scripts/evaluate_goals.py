"""Deterministic local goal/action evaluation. No model calls, synthetic data only."""
import json,os,statistics,tempfile,time
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/goals-round3';OUT.mkdir(parents=True,exist_ok=True)
def main():
 with tempfile.TemporaryDirectory(prefix='goal-metrics-',dir=ROOT/'build') as folder:
  os.environ.update(PM_DATA_DIR=str(Path(folder)/'data'),PM_APP_HOME=folder,PM_SKILLS_DIR=str(Path(folder)/'skills'),PM_TEAM_PREWARM='off')
  from backend.goals import GoalService,CreateGoal,GoalInput,AcceptAction
  from backend.memory.schema import MemoryItem
  from backend.todos import TodoInput
  service=GoalService(Path(folder)/'data');times=[];rejected=created=0
  for i in range(100):
   m=MemoryItem(memory_type='semantic',storage_tier='long',text=f'我正在准备合成项目{i}，需要核对下一步资料。',metadata={'title':f'项目{i}'})
   service.db.replace('semantic.long',[*service.db.read('semantic.long'),m.model_dump(mode='json')])
   start=time.perf_counter();g=service.create(CreateGoal(request_id=uuid4().hex,goal=GoalInput(title=f'完成项目{i}',links=[{'kind':'memory','id':m.id}])))
   d=service.detail(g['id']);assert len(d['actions'])==1
   value=AcceptAction(request_id=uuid4().hex,action_id=d['actions'][0]['id'],expected_revision=g['revision'],todo=TodoInput(title=f'人工核对项目{i}'))
   if i%2:
    rows=service.db.read('semantic.long');next(r for r in rows if r['id']==m.id)['text']='原依据已纠正';service.db.replace('semantic.long',rows)
    try:service.accept(g['id'],value)
    except ValueError:rejected+=1
    else:raise AssertionError('stale action accepted')
   else:
    result=service.accept(g['id'],value);created+=int(result['created'])
    for _ in range(2):assert service.accept(g['id'],value)['created'] is False
   times.append((time.perf_counter()-start)*1000)
  todos=service.todos.list('all');assert len(todos)==50
  result={'cases':100,'actions_created':created,'stale_sources_rejected':rejected,'successful_replay_checks':100,'duplicate_todos':len(todos)-created,'goal_auto_completions':sum(g['status']=='completed' for g in service.rows()),'model_calls':0,'chain_p50_ms':round(statistics.median(times),2),'chain_p95_ms':round(sorted(times)[94],2)}
  (OUT/'data-metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()

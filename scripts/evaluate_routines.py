"""100 synthetic routine snapshots, stale previews and replay receipts; no models."""
import json,os,statistics,tempfile,time
from datetime import date
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/routines-round4';OUT.mkdir(parents=True,exist_ok=True)
def main():
 with tempfile.TemporaryDirectory(prefix='routine-metrics-',dir=ROOT/'build') as folder:
  os.environ.update(PM_APP_HOME=folder,PM_DATA_DIR=str(Path(folder)/'data'),PM_SKILLS_DIR=str(Path(folder)/'skills'),PM_TEAM_PREWARM='off')
  from backend.routines import RoutineService,Template,Context,Start,RUNS
  from backend.goals import GoalService
  from backend.todos import TodoInput,local_now
  service=RoutineService(Path(folder)/'data');todos=GoalService(service.db.root).todos
  template=service.save(Template(name='合成周检查',steps=[{'kind':'agenda'},{'kind':'weekly_review'}]),request_id=uuid4().hex)
  durations=[];saved=rejected=0;day=local_now().date()
  for i in range(100):
   start=time.perf_counter();preview=service.preview(template['id'],Context(day=day))
   value=Start(day=day,request_id=uuid4().hex,preview_token=preview['preview_token'],expected_revision=1)
   if i%2:
    todos.create(TodoInput(title=f'其他窗口新事项{i}'))
    try:service.start(template['id'],value)
    except ValueError:rejected+=1
    else:raise AssertionError('changed snapshot was accepted')
   else:
    run=service.start(template['id'],value);saved+=1
    for _ in range(2):assert service.start(template['id'],value)['id']==run['id']
   durations.append((time.perf_counter()-start)*1000)
  rows=service.db.read(RUNS);assert len(rows)==50
  result={'cases':100,'local_runs_saved':saved,'stale_previews_rejected':rejected,'successful_replay_checks':100,
          'duplicate_runs':len(rows)-saved,'business_todos_created_by_routines':len(todos.list('all'))-rejected,
          'unrequested_ai_launches':sum(bool(s.get('child_task_id')) for r in rows for s in r['steps']),
          'model_calls':0,'chain_p50_ms':round(statistics.median(durations),2),'chain_p95_ms':round(sorted(durations)[94],2)}
  (OUT/'data-metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()

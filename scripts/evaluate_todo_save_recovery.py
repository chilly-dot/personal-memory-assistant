"""Synthetic local database recovery metrics, not a network throughput benchmark."""
import json,math,statistics,sys,tempfile,time
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.todos import TodoStore,TodoInput
from backend.todo_requests import create_once

OUT=ROOT/'build/usability-round';OUT.mkdir(parents=True,exist_ok=True)
def summary(values):
    rows=sorted(values)
    return {'samples':len(rows),'p50_ms':round(statistics.median(rows),2),'p95_ms':round(rows[math.ceil(len(rows)*.95)-1],2)}
with tempfile.TemporaryDirectory(prefix='todo-recovery-metrics-',dir=ROOT/'build') as folder:
    path=Path(folder)/'todos.json';created=[];replayed=[];equal=0
    for i in range(100):
        request=uuid4().hex;data=TodoInput(title=f'Synthetic recovery {i}')
        start=time.perf_counter();original=create_once(TodoStore(path),data,request,lambda x:x);created.append((time.perf_counter()-start)*1000)
        # The caller did not receive the result. Reopen storage and retry the
        # SAME persisted operation, just as the explicit UI recovery does.
        start=time.perf_counter();result=create_once(TodoStore(path),TodoInput(title=data.title),request,lambda x:x);replayed.append((time.perf_counter()-start)*1000)
        equal+=result==original
    rows=TodoStore(path).list('all')
    report={'scope':'local synthetic SQLite; no phone/cloud/network accuracy claim','scenarios':100,'receipts_equal':equal,
            'todos':len(rows),'unique_ids':len({r.id for r in rows}),'duplicate_rows':len(rows)-100,
            'initial_commit':summary(created),'restart_replay':summary(replayed),'model_calls':0,'model_cost_cny':0}
    assert equal==100 and len(rows)==100 and len({r.id for r in rows})==100
    (OUT/'data-metrics.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))

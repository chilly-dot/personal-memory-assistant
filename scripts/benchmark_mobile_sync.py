"""Local protocol microbenchmark, not a network, phone or production SLA test."""
import json
import math
from pathlib import Path
import statistics
import sys
import tempfile
from time import perf_counter
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from backend.api.mobile import Operation
from backend.todos import TodoInput, TodoStore
from backend import todo_sync


ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/mobile-metrics';OUT.mkdir(parents=True,exist_ok=True)


def measure(samples, fn):
    start=perf_counter();result=fn();samples.append((perf_counter()-start)*1000);return result


def summary(values):
    ordered=sorted(values)
    return {'samples':len(values),'p50_ms':round(statistics.median(values),2),
            'p95_ms':round(ordered[math.ceil(len(ordered)*.95)-1],2),'max_ms':round(max(values),2)}


with tempfile.TemporaryDirectory(prefix='mobile-metrics-',dir=ROOT/'build') as folder:
    store=TodoStore(Path(folder)/'todos.json')
    seeded=store.create_many([TodoInput(title=f'Synthetic todo {i}') for i in range(12)],source_id='synthetic-batch')
    writes=[];replays=[];reads=[];conflicts=0;operations=[]
    for i in range(40):
        op=Operation(operation_id=uuid4().hex,item_id=uuid4().hex,base_revision=0,action='create',values={'title':f'Synthetic mobile {i}'})
        result=measure(writes,lambda:todo_sync.push(store,'synthetic-device',op));operations.append(op)
        replay=measure(replays,lambda:todo_sync.push(store,'synthetic-device',op))
        assert result==replay
        measure(reads,lambda:todo_sync.pull(store))
    for op in operations[:20]:
        stale=Operation(operation_id=uuid4().hex,item_id=op.item_id,base_revision=0,action='update',values={'title':'stale'})
        response=todo_sync.push(store,'synthetic-device',stale)
        conflicts+=not response['ok']
    rows=store.list('all')
    report={'scope':'local SQLite protocol only; synthetic data; no HTTP/phone/network/SLA inference',
            'todos':len(rows),'expected_todos':52,'replay_attempts':40,'duplicate_todos':len(rows)-52,
            'stale_attempts':20,'stale_rejected':conflicts,'write':summary(writes),'replay':summary(replays),'pull_full_journal':summary(reads),'model_calls':0,'model_cost_cny':0}
    assert len(rows)==52 and conflicts==20
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))

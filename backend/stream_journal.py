"""Durable display patches, isolated by the account's task database."""
import asyncio,json
from uuid import uuid4
from .runtime_paths import ScopedDict
cache=ScopedDict()
signals=ScopedDict()
LIMIT=64000
TERMINAL={'completed','failed','paused','interrupted','cancelled','waiting_input','waiting_approval'}
def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS stream_heads (id TEXT PRIMARY KEY,seq INTEGER NOT NULL,checkpoint_seq INTEGER NOT NULL,body TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS stream_events (id TEXT NOT NULL,seq INTEGER NOT NULL,body TEXT NOT NULL,PRIMARY KEY(id,seq))')
def key(store,identity):return (str(store.path.resolve()),identity)
def apply(state,event):
    result={**state,**{k:v for k,v in event.items() if k not in ('type','reasoning_delta','answer_delta')}}
    for field in ('reasoning','answer'):
        if field+'_delta' in event:result[field]=state.get(field,'')+event[field+'_delta']
    return result
def load(db,store,identity):
    schema(db);head=db.execute('SELECT seq,checkpoint_seq,body FROM stream_heads WHERE id=?',(identity,)).fetchone()
    if not head:return None
    existing=cache.get(key(store,identity))
    if existing and existing['seq']==head[0]:return dict(existing)
    state=json.loads(head[2])
    for (raw,) in db.execute('SELECT body FROM stream_events WHERE id=? AND seq>? ORDER BY seq',(identity,head[1])):state=apply(state,json.loads(raw))
    return state
def patch(before,after):
    event={'protocol':2,'type':'patch','seq':after['seq'],'epoch':after['epoch']}
    for field,value in after.items():
        if field in ('seq','epoch','protocol') or before.get(field)==value:continue
        old=before.get(field)
        if field in ('reasoning','answer') and value.startswith(old or ''):event[field+'_delta']=value[len(old or ''):]
        else:event[field]=value
    return event
def write(db,identity,before,value):
    if before and all(before.get(k)==v for k,v in value.items()):return before
    after={**value,'protocol':2,'seq':(before or {}).get('seq',0)+1,'epoch':(before or {}).get('epoch') or uuid4().hex}
    if not before:db.execute('INSERT INTO stream_heads VALUES (?,?,?,?)',(identity,after['seq'],after['seq'],json.dumps(after,ensure_ascii=False)))
    else:
        db.execute('INSERT INTO stream_events VALUES (?,?,?)',(identity,after['seq'],json.dumps(patch(before,after),ensure_ascii=False)))
        if after['seq']%64==0 or value.get('final') or before.get('run_id')!=value.get('run_id'):
            db.execute('UPDATE stream_heads SET seq=?,checkpoint_seq=?,body=? WHERE id=?',(after['seq'],after['seq'],json.dumps(after,ensure_ascii=False),identity))
        else:db.execute('UPDATE stream_heads SET seq=? WHERE id=?',(after['seq'],identity))
        db.execute('DELETE FROM stream_events WHERE id=? AND seq<=?',(identity,after['seq']-256))
    return after
def publish(store,identity,state):
    if not state:return
    k=key(store,identity);old=cache.get(k);changed=not old or (old['epoch'],old['seq'])!=(state['epoch'],state['seq']);cache[k]=state
    while len(cache)>20:cache.pop(next(iter(cache)))
    item=signals.get(k)
    if changed and item and not item[0].is_closed():item[0].call_soon_threadsafe(item[1].set)
def record_task(db,store,task):
    if task.get('kind')!='conversation':return None
    identity=task['id'];before=load(db,store,identity);run=task.get('stream_run_id') or identity
    state=before if before and before.get('run_id')==run else {}
    status=task.get('status','created')
    value={'run_id':run,'reasoning':(state.get('reasoning') or task.get('reasoning',''))[-LIMIT:],
           'answer':(task.get('reply','') if status=='completed' else state.get('answer',''))[-LIMIT:],
           'status':status,'phase':task.get('phase',status) if status=='running' else status,'round':task.get('calls',0),
           'final':status in TERMINAL,'verified':status=='completed','error':task.get('error','')}
    acceptance=task.get('acceptance') or {}
    value['result_label']=('部分要求尚未完成，请核对任务清单' if acceptance.get('outcome')=='partial' else {'passed':'交付检查通过，内容仍可核对','needs_attention':'已结束，交付结果需要核对','not_applicable':'已回复','not_evaluated':'已结束，结果待核对'}.get(acceptance.get('status'),'已回复，请核对结果')) if status=='completed' else ''
    return write(db,identity,before,value)
def preview(store,task,value,baseline='',reset=False):
    with store.connection() as db:
        db.execute('BEGIN IMMEDIATE')
        before=load(db,store,task['id'])
        if not reset and (not before or before.get('final') or before.get('run_id')!=(task.get('stream_run_id') or task['id'])):return before
        state={k:v for k,v in (before or {}).items() if k not in ('seq','epoch','protocol')}
        state.update(run_id=task.get('stream_run_id') or task['id'],reasoning=(baseline+value['reasoning'])[-LIMIT:],answer=value['answer'][-LIMIT:],round=task['calls'])
        if reset:state.update(status='running',phase='planning',final=False,verified=False,error='')
        after=write(db,task['id'],before,state)
    publish(store,task['id'],after);return after
def replay(store,identity,cursor=''):
    with store.connection() as db:
        state=load(db,store,identity)
        if not state:return [],None
        try:epoch,number=cursor.split(':');number=int(number)
        except (ValueError,AttributeError):epoch,number='',-1
        if epoch==state['epoch'] and number==state['seq']:return [],state
        rows=db.execute('SELECT body FROM stream_events WHERE id=? AND seq>? ORDER BY seq',(identity,number)).fetchall() if epoch==state['epoch'] and 0<=number<state['seq'] else []
        events=[json.loads(r[0]) for r in rows]
        if events and events[0]['seq']==number+1 and events[-1]['seq']==state['seq']:return events,state
        return [{**state,'type':'snapshot'}],state
def signal(store,identity):
    k=key(store,identity);loop=asyncio.get_running_loop();old=signals.get(k)
    if not old or old[0] is not loop:signals[k]=(loop,asyncio.Event(),1)
    else:signals[k]=(old[0],old[1],old[2]+1)
    return signals[k][1]
def release(store,identity,event):
    k=key(store,identity);old=signals.get(k)
    if old and old[1] is event:
        if old[2]>1:signals[k]=(old[0],old[1],old[2]-1)
        else:signals.pop(k,None)
def forget(db):
    schema(db);db.execute('DELETE FROM stream_heads');db.execute('DELETE FROM stream_events')

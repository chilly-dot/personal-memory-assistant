"""Deterministic uncompressed payload comparison using the actual durable patch encoder."""
import json,os,sys,tempfile,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));OUT=ROOT/'build/reliability-round1';OUT.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(prefix='stream-metrics-',dir=ROOT/'build') as folder:
    os.environ.update(PM_DATA_DIR=str(Path(folder)/'data'),PM_APP_HOME=folder,PM_SKILLS_DIR=str(Path(folder)/'skills'),LOCALAPPDATA=str(Path(folder)/'local'),PM_TEAM_PREWARM='off')
    from backend.job_agent import TaskStore
    from backend import live_output,stream_journal as journal
    store=TaskStore();task={'id':'synthetic','kind':'conversation','status':'running','stream_run_id':'run','calls':1,'reasoning':'','reply':''};store.save(task);live_output.begin(task,store)
    initial=journal.replay(store,task['id'])[1];cursor=initial['epoch']+':'+str(initial['seq'])
    encode=lambda v:len(('data: '+json.dumps(v,ensure_ascii=False)+'\n\n').encode('utf-8'))
    old_bytes=0;new_bytes=encode({**initial,'type':'snapshot'});old_frames=0
    reasoning='合成依据😀。'*1200;answer='合成回答中的个人项目记录。😀'*2400
    for i in range(1,121):
        value={'reasoning':reasoning[:i*40],'answer':answer[:i*200]}
        old_bytes+=encode({**value,'round':1,'status':'running'});old_frames+=1
        live_output.update(task,value,'',store)
        frames,latest=journal.replay(store,task['id'],cursor)
        new_bytes+=sum(encode(f)+len(('id: '+f['epoch']+':'+str(f['seq'])+'\n').encode()) for f in frames)
        cursor=latest['epoch']+':'+str(latest['seq'])
    journal.cache.clear();persisted=journal.replay(store,task['id'])[1]
    assert persisted['answer']==value['answer'] and persisted['reasoning']==value['reasoning']
    result={'scope':'120 controlled synthetic updates; uncompressed SSE body, not measured network transfer','updates':old_frames,'baseline_cumulative_bytes':old_bytes,'resumable_patch_bytes':new_bytes,'reduction_fraction':1-new_bytes/old_bytes,'answer_characters':len(persisted['answer']),'reasoning_characters':len(persisted['reasoning']),'restart_snapshot_matches':True,'model_calls':0}
    (OUT/'payload-metrics.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))
    path=OUT/'render-benchmark.json'
    if path.exists():
        rows=json.loads(path.read_text('utf-8'));summary={kind:{'runs':len([r for r in rows if r['kind']==kind]),'markdown_calls':[r['calls'] for r in rows if r['kind']==kind],'median_markdown_ms':round(statistics.median(r['markdown_ms'] for r in rows if r['kind']==kind),3),'median_burst_ms':round(statistics.median(r['elapsed_ms'] for r in rows if r['kind']==kind),3),'same_final_structure':len({r['final_paragraphs'] for r in rows})==1} for kind in ('before','after')}
        (OUT/'render-summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8');print(json.dumps(summary))

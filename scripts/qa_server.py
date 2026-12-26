"""Synthetic-only visual test host; never imported by the production application."""
import argparse,asyncio,json,os,sys
from datetime import datetime,timedelta,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,required=True);args=parser.parse_args()
directory=Path(os.environ['PM_DATA_DIR']).resolve()
assert directory.is_relative_to((ROOT/'build').resolve()),'QA must use build/ isolated data'
from backend.main import app
from backend import accounts
from backend.runtime_paths import account_scope
from backend.daily_reminders import daily_reminders
from backend import daily_reminders as reminder_module
from backend.memory.schema import MemoryItem
from fastapi.responses import JSONResponse, HTMLResponse

QA_TIME_MS=1795161600000
# The browser already uses this synthetic time. Keep the isolated reminder host
# on the same date so a real midnight cannot resurrect a modal mid-screenshot.
# This module is never imported by production; reminder confirmation is unchanged.
reminder_module.local_now=lambda:datetime.fromtimestamp(QA_TIME_MS/1000,timezone(timedelta(hours=8)))
from backend import todo_alarms as alarm_module
alarm_module.local_now=reminder_module.local_now
from backend import proactive as proactive_module
proactive_module.local_now=reminder_module.local_now
account=accounts.register('视觉验收账号','synthetic-qa-password')
asyncio.run(accounts.activate(account))
with account_scope(account['id']):
    # The visual suite exercises PPT as an installed extension. Only populate
    # this disposable test account, without depending on dist/ or Office.
    if os.environ.get('PM_QA_PPT') == '1':
        import shutil
        from backend import plugins
        from build_plugins import web_files, owner
        target = plugins.package_root('ppt')
        assert target.resolve().is_relative_to(directory)
        target.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/'extensions/ppt/view.html',target/'view.html')
        for path,rel in web_files():
            if owner(rel)=='ppt':
                dest = target/'frontend'/rel
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(path,dest)
        plugins.save({'ppt':dict(enabled=True,agent=False,sha256=plugins.CATALOG['ppt']['sha256'])})
        plugins.update_navigation(plugins.Navigation(pinned=['ppt']))
    snap=daily_reminders.snapshot();daily_reminders.acknowledge(snap['date'],snap['review_id'])
state='empty'
TEXT='合成研究项目：雷达数据处理、数据核验与实验复现。'
items=[MemoryItem(id=f'{i+1:032x}',memory_type='semantic',storage_tier='long',text=TEXT*8,metadata={'title':TEXT*3},category='project',created_at=1795000000000,updated_at=1795000000000).model_dump() for i in range(8)]
task={'id':'f'*32,'kind':'conversation','input':{'text':TEXT,'permission':'automatic'},'status':'completed','created_at':'2026-11-20T00:00:00','updated_at':'2026-11-20T00:00:00','reply':'## 资料核对完成\n\n'+TEXT*16,'error':'','events':[],'observations':[],'calls':2,'pending':None,'outputs':[],'question':''}
paths={'/api/stats','/api/memory/entries','/api/skills','/api/ppt/list','/api/conversation-agent/tasks'}
avatar_task={**task,'id':'a'*32,'input':{'text':'合成头像状态验证','permission':'automatic'},'status':'running','phase':'planning','reply':'','events':[],'observations':[],'sources':{},'question':'','error':''}
avatar_created=False
avatar_failure=False

@app.post('/qa/avatar')
async def avatar_state(request:__import__('fastapi').Request):
    global avatar_failure
    data=await request.json();avatar_failure=bool(data.get('network_failure',False))
    if data.get('status'):
        status=data['status'];avatar_task.update(status=status,phase='planning' if status=='running' else status,
            reply='合成回复已完成。' if status=='completed' else data.get('reply',''),
            question='请补充合成信息' if status=='waiting_input' else '',error='合成执行失败' if status=='failed' else '')
    return {'ok':True}

@app.post('/qa/state')
async def set_state(request:__import__('fastapi').Request):
    global state
    value=(await request.json())['state']
    assert value in {'empty','long','loading','error','recoverable','evidence','chat-reference','alarm','proactive','avatar'}
    state=value
    if value=='proactive':
        from backend.proactive import suggestions
        from backend.persistence.core_store import CoreStore
        now=reminder_module.local_now();stamp=int(now.timestamp()*1000)
        with account_scope(account['id']):
            db=CoreStore()
            db.replace('semantic.long',[
                MemoryItem(id='proactive-project',memory_type='semantic',storage_tier='long',text='我正在开发个人记忆助手RAG项目，近期在核验召回率。',metadata={'topic':'个人记忆助手'},created_at=stamp-86400000,updated_at=stamp-86400000).model_dump(),
                MemoryItem(id='proactive-history',memory_type='semantic',storage_tier='long',text='个人记忆助手以前出现过检索漏召回，保存过逐题失败样例。',metadata={'topic':'个人记忆助手'},created_at=stamp-100*86400000,updated_at=stamp-100*86400000).model_dump()])
            db.replace('working.short',[MemoryItem(id='proactive-user',memory_type='working',storage_tier='short',text='我今天很沮丧，想慢慢来。',metadata={'role':'user'},created_at=stamp,updated_at=stamp).model_dump()])
            await suggestions.check(now)
    if value == 'recoverable':
        import hashlib
        from backend.pptgen import pipeline
        from backend.pptgen.spec import DeckSpec, DeckSlide, Outline, OutlineSlide
        with account_scope(account['id']):
            pid='synthetic-resume'
            pdir=pipeline.presentation_dir(pid)
            outline=Outline(scenario='literature', title='合成恢复验证', illustration_limit=0, slides=[OutlineSlide(title='资料核验')])
            spec=DeckSpec(scenario='literature', qa_profile='group-meeting', title='合成恢复验证', slides=[DeckSlide(title='资料核验', bullets=['仅供隔离检查'])])
            pipeline._atomic_write_json(pdir/'generation-input.json', {'schema':1,'outline':outline.model_dump(),'source_texts':[['test','合成资料'*100]],'memories_text':'（无）'})
            pipeline._atomic_write_json(pdir/'generation-checkpoint.json', {'schema':1,'input_sha256':hashlib.sha256((pdir/'generation-input.json').read_bytes()).hexdigest(),'spec':spec.model_dump(),'warnings':[]})
            pipeline._atomic_write_json(pdir/'meta.json', {'id':pid,'title':'合成恢复验证','status':'failed','created_at':'2026-11-20','error':'合成中断','failed_stage':'write'})
            def render(spec, directory):
                pipeline._atomic_write_json(directory/'deck.json', spec.model_dump())
                (directory/'deck.pptx').write_bytes(b'synthetic-qa-artifact')
            pipeline._run_node_renderer=render
            pipeline.detect_tools=lambda: {}
            pipeline._render_previews=lambda *args: None
            pipeline._run_qa=lambda *args: ({'issues':[]},[])
    return {'state':state}


@app.post('/qa/evidence')
async def seed_evidence():
    """Isolated synthetic fixture, real extraction/receipt/API; no model calls."""
    from uuid import uuid4
    from backend import conversation_agent as agent,document_evidence,ai_quality,job_agent
    from backend.api.attachments import save_upload
    from backend.evaluation.workflow_cases import build_files
    global state
    with account_scope(account['id']):
        source=build_files(directory/'evidence-fixtures')/'Atlas_policy.pdf'
        meta=save_upload(source.name,None,source.read_bytes())
        row={**task,'id':uuid4().hex,'sources':{},'messages':[],'observations':[],
             'input':agent.AgentInput(text='Atlas项目的报销上限是多少？',attachments=[meta]).model_dump(),
             'reply':'Atlas项目报销上限为480元。'}
        store=job_agent.TaskStore();store.save(row)
        args=agent.TOOLS.validate('parse_document',{'file_id':meta['file_id']})
        await agent.perform(store,row,'parse_document',args)
        sid=next(s['source_id'] for s in row['evidence_sources'].values() if '480' in s['text'])
        row['quality']=ai_quality.finish_check(row,[],[{'source_id':sid,'quote':'Atlas reimbursement cap: 480 CNY.','claim':row['reply']}],row['reply'])
        row['phase']='completed';store.save(row)
    state='evidence'
    return {'task_id':row['id'],'citation_id':row['citations'][0]['id'],'file_id':meta['file_id'],'resource_id':meta['resource_id']}


@app.post('/qa/reliability')
async def seed_reliability():
    from uuid import uuid4
    from backend import conversation_agent as agent,job_agent,task_plan,task_acceptance,grounded_facts
    from backend.api.attachments import save_upload
    global state
    with account_scope(account['id']):
        request='读取通知.txt，创建两项待办，再生成Word文档“合成安排”，核对Atlas项目不同版本资料。'
        row={**task,'id':uuid4().hex,'sources':{},'messages':[{'role':'user','content':request}],'observations':[],
             'input':agent.AgentInput(text=request).model_dump(),'created_at':job_agent.stamp(),
             'status':'running','reply':'报名待办和文档已保存，还缺少参会待办。','question':'请补充参会安排'}
        files=[save_upload(name,None,text.encode()) for name,text in [('通知.txt','报名截止2026年12月10日18:00。'),
               ('Atlas_2025.txt','Atlas项目报销上限为480元。'),('Atlas_2026.txt','Atlas项目报销上限为580元。')]]
        row['input']['attachments']=files
        task_plan.update(row,{'items':[{'kind':'read','user_quote':'读取通知.txt','filename':'通知.txt'},
                 {'kind':'todo','user_quote':'创建两项待办','count':2},
                 {'kind':'document','user_quote':'生成Word文档“合成安排”','title':'合成安排','format':'docx'}]})
        store=job_agent.TaskStore();store.save(row)
        for file in files:await agent.perform(store,row,'read_attachment',{'file_id':file['file_id'],'offset':0})
        todo=await agent.perform(store,row,'create_todo',agent.TOOLS.validate('create_todo',{'title':'合成报名'}))
        await agent.perform(store,row,'create_document',agent.TOOLS.validate('create_document',{'title':'合成安排','content':'合成报名安排'}))
        row['evidence_conflicts']=grounded_facts.conflicts(row)
        row.update(status='waiting_input',phase='waiting_input',acceptance=task_acceptance.evaluate(row))
        store.save(row)
    state='evidence'
    return {'task_id':row['id'],'todo_id':todo['todo_id']}

@app.middleware('http')
async def fixtures(request,call_next):
    global avatar_created
    path=request.url.path
    if state=='avatar':
        if path=='/api/chat/history':return JSONResponse([{'metadata':{'role':'assistant'},'text':'历史合成回复保持静态。','created_at':QA_TIME_MS}])
        if path=='/api/conversation-agent/tasks':
            if request.method=='POST':avatar_created=True;return JSONResponse(avatar_task)
            return JSONResponse({'tasks':[avatar_task] if avatar_created else []})
        if path=='/api/conversation-agent/tasks/'+'a'*32:
            return JSONResponse({'detail':'合成网络中断'},503) if avatar_failure else JSONResponse(avatar_task)
        if path=='/api/conversation-agent/tasks/'+'a'*32+'/cancel':
            avatar_task.update(status='cancelled',reply='');return JSONResponse(avatar_task)
    if path=='/api/todos/alarms/poll' and state!='alarm':
        return JSONResponse({'items':[],'total':0,'has_more':False,'should_ring':False,'critical_pending':False,'ring_ids':[],'timezone':'Asia/Shanghai'})
    if state=='chat-reference' and path=='/api/chat/history':
        # Synthetic reference composition, returned through the real history renderer.
        history=[
            {'metadata':{'role':'assistant'},'text':'## 研究框架示意图.png\n\n同一份资料还有（别拿错）\n\n- 实验记录的说明文档：研究框架说明.docx（合成演示资料）\n\n调取方式：现在可以直接在对话中查看、下载原件；如果需要将图片放入研究报告，说明文档标题和插入位置即可。\n\n请先核对资料版本与适用范围，再用于正式汇报。涉及个人信息时，先完成脱敏处理。','created_at':QA_TIME_MS},
            {'metadata':{'role':'user'},'text':'我要的是图片','created_at':QA_TIME_MS},
            {'metadata':{'role':'assistant'},'text':'明白，你要的是图片本身。它已保存在合成演示资料中，这里直接提供图片文件，不需要自己寻找文件路径。\n\n### 你的演示素材（PNG 图片）\n\n- 文件名：猫咪助手演示素材.png\n- 格式类型：PNG，清晰原图\n- 资料版本：当前演示版本\n- 获取方式：[下载 PNG 原图](/static/assets/chat-reference/11_cat_robot.png)\n\n### 同份资料还有（别拿错）\n\n- 实验记录说明文档，包含研究背景、处理流程和图表注释。\n- 图片可以继续插入Word或学术PPT；请告诉我对应的页码或章节。','created_at':QA_TIME_MS}]
        for item in history:item['text']=item['text'].replace('](/static/',f']({request.base_url}static/')
        return JSONResponse(history)
    if state=='chat-reference' and path=='/api/events':
        from starlette.responses import StreamingResponse
        async def reference_events():
            yield 'data: '+json.dumps({'ts':QA_TIME_MS,'memory_type':'system','type':'system.info','summary':'SSE connected'})+'\n\n'
            for i in range(8):
                ev={'ts':QA_TIME_MS-i*12000,'memory_type':'working','type':'memory.write','summary':('evicted 1 → episodic' if i%2==0 else '+1 working · total=21')}
                yield 'data: '+json.dumps(ev)+'\n\n'
            while True:
                await asyncio.sleep(15)
                yield ': keepalive\n\n'
        return StreamingResponse(reference_events(),media_type='text/event-stream')
    if path=='/':
        html=(ROOT/'frontend/index.html').read_text(encoding='utf-8')
        freeze='<script>const NativeDate=Date;globalThis.Date=class extends NativeDate{constructor(...a){super(...(a.length?a:[1795161600000]))}static now(){return 1795161600000}};</script>'.replace('1795161600000',str(QA_TIME_MS))
        # Disable entrance transforms before the first render/scrollIntoView, rather than mid-animation.
        stable='<style>*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}</style>'
        return HTMLResponse(html.replace('<head>','<head>'+freeze+stable))
    if path == '/api/ppt/list' and state == 'recoverable': return await call_next(request)
    if path in paths and request.method=='GET':
        if state=='evidence' and path=='/api/conversation-agent/tasks':return await call_next(request)
        mode=state
        if mode=='loading':await asyncio.sleep(60)
        if mode=='error':return JSONResponse({'detail':'合成加载失败，请重试'},503)
        populated=mode=='long'
        if path=='/api/stats':
            return JSONResponse({'totals':{'semantic':128 if populated else 0,'episodic':8 if populated else 0,'attachments':6 if populated else 0},'todos':{'completed':3,'total':8} if populated else {},'growth':[{'date':'2026-11-18','count':20},{'date':'2026-11-19','count':80},{'date':'2026-11-20','count':128}] if populated else [],'by_category':{'project':80,'work':48} if populated else {},'top_accessed':[{'title':TEXT*4,'count':25}] if populated else []})
        if path=='/api/memory/entries':return JSONResponse(items if populated else [])
        if path=='/api/skills':return JSONResponse({'directory':'C:/SyntheticQA/skills','skills':[{'name':'research-helper','description':TEXT*5,'enabled':True}] if populated else []})
        if path=='/api/ppt/list':return JSONResponse({'items':[{'id':'synthetic-ppt','title':TEXT*4,'scenario_label':'研究进展 / 组会汇报','page_count':12,'created_at':'2026-11-20','status':'done'}] if populated else []})
        if path=='/api/conversation-agent/tasks':return JSONResponse({'tasks':[task] if populated else []})
    if path=='/api/conversation-agent/tasks/'+'f'*32:return JSONResponse(task)
    return await call_next(request)

if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=args.port,log_level='warning',access_log=False)

"""Isolated synthetic jobs and explicit faults, never imported by production."""
import asyncio,json,time
from pathlib import Path
from uuid import uuid4
from types import SimpleNamespace
from fastapi.responses import JSONResponse,StreamingResponse,Response
from backend.main import app
from backend import conversation_agent as agent,job_agent as jobs,live_output
from backend.api import conversation_agent as api

state={'tick':0,'finish':False,'drop_start':False,'disconnect':0,'starts':0,'posts':0,'stream_gets':0,'task_reads':0,'cursors':[]}
TEXT='## 合成任务结果\n\n'+('这是用来验证长回答恢复的合成文本，包含中文与 emoji 😀。\n'*600)
api.config=SimpleNamespace(get_llm_cfg=lambda:{'base_url':'https://synthetic.invalid','api_key':'synthetic-key'})
original_get=api.get_task
def counted(identity):state['task_reads']+=1;return original_get(identity)
api.get_task=counted
def launch(store,task,approved=None):
    state['starts']+=1
    task.update(status='running',stream_run_id=uuid4().hex,phase='planning',error='');store.save(task)
    async def feed():
        try:
            live_output.begin(task,store);last=-1
            while not state['finish']:
                if state['tick']!=last:
                    last=state['tick'];live_output.update(task,{'reasoning':'合成思考，仅用于断线和刷新测试。','answer':TEXT[:last*200]},'',store)
                await asyncio.sleep(.025)
            task.update(status='completed',phase='completed',reply=TEXT,reasoning='合成思考，仅用于断线和刷新测试。',acceptance={'status':'not_applicable'})
            await agent.remember_message(task,'assistant',TEXT)
            store.save(task)
        except asyncio.CancelledError:
            current=store.get(task['id'])
            if current['status']=='running':current.update(status='interrupted',error='合成进程中断');store.save(current)
            raise
        finally:jobs.ACTIVE.pop(jobs.task_key(store,task['id']),None)
    runner=asyncio.create_task(feed());jobs.ACTIVE[jobs.task_key(store,task['id'])]=runner
agent.launch=launch

@app.post('/qa/reliability/state')
async def update(value:dict):state.update(value);return state
@app.get('/qa/reliability/state')
async def status():return state
@app.get('/qa/reliability/baseline-render.js')
async def baseline():
    source=(Path(__file__).resolve().parents[1]/'build/reliability-round1/baseline/streamed-reply.js').read_text('utf-8')
    return Response(source.replace("'./markdown.js?v=table1'","'/static/components/markdown.js?v=table1'"),media_type='text/javascript')

@app.get('/qa/reliability/render/{kind}.js')
async def render_module(kind:str):
    root=Path(__file__).resolve().parents[1]
    source=(root/('build/reliability-round1/baseline/streamed-reply.js' if kind=='before' else 'frontend/components/streamed-reply.js')).read_text('utf-8')
    source=source.replace("import {mdToHtml} from './markdown.js?v=table1';","import {mdToHtml as renderMarkdown} from '/static/components/markdown.js?v=table1';const mdToHtml=text=>{const start=performance.now();const result=renderMarkdown(text);window.qaRenderMetrics.calls++;window.qaRenderMetrics.markdown_ms+=performance.now()-start;return result;};")
    source=source.replace("'./stream-state.js'","'/static/components/stream-state.js'")
    return Response(source,media_type='text/javascript')

@app.middleware('http')
async def faults(request,call_next):
    path=request.url.path
    if path=='/api/conversation-agent/tasks' and request.method=='POST':
        state['posts']+=1;response=await call_next(request)
        if state['drop_start'] and response.status_code==202:
            state['drop_start']=False
            return JSONResponse({'detail':'合成：启动已登记但响应丢失，请核对原启动'},503)
        return response
    if path.endswith('/stream') and path.startswith('/api/conversation-agent/tasks/'):
        state['stream_gets']+=1;state['cursors'].append(request.query_params.get('cursor',''));state['cursors']=state['cursors'][-30:]
        response=await call_next(request)
        async def broken():
            try:
                async for chunk in response.body_iterator:
                    yield chunk
                    if state['disconnect']>0 and b'data:' in chunk:
                        state['disconnect']-=1;break
            finally:await response.body_iterator.aclose()
        return StreamingResponse(broken(),media_type='text/event-stream')
    return await call_next(request)

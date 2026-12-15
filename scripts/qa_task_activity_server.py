"""Synthetic task/readiness fixtures for UI QA only; production never imports this module."""
from fastapi import Request
from fastapi.responses import JSONResponse,Response
from fastapi.responses import StreamingResponse
import asyncio,json
from backend.main import app

state={'ready':False,'status':'completed','created':False,'probe':None,'approval':None,'fail_task':False}
identity='b'*32
def task():
    pending={'tool':'create_todo','reason':'合成通知需要先核对截止日期','arguments':{'title':'核对合成待办','notes':'仅用于界面确认测试','due_at':None,'priority':'normal','repeat':'none'}} if state['status']=='waiting_approval' else None
    return {'id':identity,'kind':'conversation','status':state['status'],'phase':state['status'],'input':{'text':'合成：查看今天的安排','permission':'automatic'},
            'created_at':'2026-12-10T10:00:00','updated_at':'2026-12-10T10:01:00','reply':'合成回复：今天的安排已整理，请核对原始资料。' if state['status']=='completed' else '',
            'calls':1,'events':[{'tool':'plan','message':'合成：整理输入后核对结果'}],
            'observations':[{'tool':'list_todos','result':{'items':[]}}], 'error':'合成服务暂时不可用' if state['status']=='failed' else '',
            'pending':pending,'reasoning':'先核对资料，再形成回答。<script>仅为测试文字</script>' if state.get('streaming') else '', 'question':'请补充日期' if state['status']=='waiting_input' else '',
            'acceptance':{'status':'not_applicable'},'outputs':[]}

@app.post('/qa/activity/state')
async def set_state(value:dict):
    state.update(value);return state

@app.get('/qa/activity/state')
async def get_state():return state

@app.middleware('http')
async def fixtures(request:Request,call_next):
    path=request.url.path
    if path=='/api/settings/local-embedding':return JSONResponse({'provider':'local-e5','ready':state['ready'],'paid_calls':0})
    if path=='/api/settings/test_embed':
        state['probe']=await request.json();return JSONResponse({'ok':True,'note':'合成测试通过；未运行推理或访问远程服务'})
    if path=='/api/conversation-agent/tasks':
        if request.method=='POST':state['created']=True;return JSONResponse(task())
        return JSONResponse({'tasks':[task()] if state['created'] else []})
    base='/api/conversation-agent/tasks/'+identity
    if path==base+'/stream' and state.get('streaming'):
        async def output():
            for answer in ('','流式','流式回答正在逐步到达。'):
                yield 'data: '+json.dumps({'reasoning':'先核对资料，再形成回答。<script>仅为测试文字</script>','answer':answer,'status':'running'})+'\n\n'
                await asyncio.sleep(.25)
            while state['status']=='running':
                yield ': keepalive\n\n';await asyncio.sleep(.1)
            yield 'data: '+json.dumps({'reasoning':'先核对资料，再形成回答。<script>仅为测试文字</script>','answer':task()['reply'],'status':state['status'],'final':True})+'\n\n'
        return StreamingResponse(output(),media_type='text/event-stream')
    if path==base:return JSONResponse({'detail':'合成网络故障'},503) if state['fail_task'] else JSONResponse(task())
    if path==base+'/approve':
        state['approval']=await request.json();state['status']='completed';return JSONResponse(task())
    if path==base+'/cancel':state['status']='cancelled';return JSONResponse(task())
    if path==base+'/download':return Response('synthetic execution record',media_type='text/plain',headers={'Content-Disposition':'attachment; filename="synthetic-task.txt"'})
    return await call_next(request)

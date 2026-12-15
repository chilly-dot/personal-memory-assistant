"""Fourth-round QA: real app paths/storage/agent, synthetic model and response faults."""
import asyncio,json,re
from scripts.qa_memory_round2_server import app
from backend.llm.client import llm_client
from fastapi.responses import JSONResponse
state={'drop_start':False,'mode':'ask','model_calls':0}
@app.post('/api/qa/routines/state')
async def update(value:dict):state.update(value);return state
@app.get('/api/qa/routines/state')
async def snapshot():return state
async def chat(messages,*args,**kwargs):
    state['model_calls']+=1
    await asyncio.sleep(.02)
    if kwargs.get('on_delta'):await kwargs['on_delta']({'reasoning':'合成：读取本次流程资料。','answer':''})
    return json.dumps({'tool':'request_input' if state['mode']=='ask' else 'finish','arguments':{},'reason':'合成流程验收',
                       'message':'请补充本次计划偏好的时间。' if state['mode']=='ask' else '合成流程回复：已核对现有记录，说明已保留。'},ensure_ascii=False)
llm_client.chat=chat
@app.middleware('http')
async def faults(request,call_next):
    response=await call_next(request)
    if request.method=='POST' and re.fullmatch('/api/routines/templates/[a-f0-9]{32}/runs',request.url.path) and state['drop_start'] and response.status_code==201:
        state['drop_start']=False;return JSONResponse({'detail':'合成：执行已保存但响应丢失，请核对原保存'},503)
    return response

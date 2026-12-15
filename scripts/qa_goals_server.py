"""Isolated goal UI fault injection; actual app routes and persistence remain in use."""
from scripts.qa_memory_round2_server import app
from fastapi.responses import JSONResponse

state={'drop_create':False}
@app.post('/api/qa/goals/fault')
async def fault(value:dict):state.update(value);return state
@app.middleware('http')
async def faults(request,call_next):
    response=await call_next(request)
    if request.url.path=='/api/goals' and request.method=='POST' and state['drop_create'] and response.status_code==201:
        state['drop_create']=False
        return JSONResponse({'detail':'合成：目标已保存但响应丢失，请核对原保存'},503)
    return response

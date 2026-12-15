"""Isolated browser-test fault injection; never imported by production main."""
import asyncio
from fastapi.responses import JSONResponse
from backend.main import app

fault={'drop_create':False,'fail_list':False,'list_requests':0,'old_backend':False}

@app.post('/qa/usability/fault')
async def set_fault(value:dict):
    fault.update(value);return {'ok':True}

@app.get('/qa/usability/counts')
async def counts():return {'list_requests':fault['list_requests']}

@app.middleware('http')
async def simulate(request,call_next):
    if request.url.path=='/api/todos/save-capabilities' and fault['old_backend']:
        return JSONResponse({'detail':'合成旧版后端'},404)
    if request.url.path=='/api/todos' and request.method=='GET':
        fault['list_requests']+=1
        if fault['fail_list']:
            fault['fail_list']=False
            return JSONResponse({'detail':'合成加载故障'},503)
    response=await call_next(request)
    if request.url.path=='/api/todos' and request.method=='POST' and response.status_code==201 and fault['drop_create']:
        fault['drop_create']=False
        await asyncio.sleep(2)
        return JSONResponse({'detail':'合成：服务器已提交但返回失败响应'},503)
    return response

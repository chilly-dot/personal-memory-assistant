"""Local UI verification only; optional fault switch never affects the normal app."""
import os
import sys
from pathlib import Path
repo=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(repo))
os.environ['PM_DATA_DIR']=str(repo/'build'/'stats-ui-reference'/'data')
os.environ['PM_SKILLS_DIR']=str(repo/'build'/'stats-ui-reference'/'skills')
os.environ['PM_TEAM_PREWARM']='off'
from backend.main import app
from fastapi.responses import JSONResponse
import uvicorn

@app.middleware('http')
async def stats_test_fault(request,call_next):
    if request.url.path=='/api/stats' and (repo/'build'/'stats-ui-reference'/'api-failure.flag').is_file():
        return JSONResponse({'detail':'合成验收：统计数据源暂不可用'},status_code=503)
    if request.url.path=='/api/stats' and (repo/'build'/'stats-ui-reference'/'api-empty.flag').is_file():
        return JSONResponse({'totals':{'semantic':0,'episodic':0,'working':0,'attachments':0},'todos':{'total':0,'pending':0,'completed':0,'overdue':0},'by_category':{},'growth':[],'top_accessed':[]})
    return await call_next(request)

if __name__=='__main__':
    uvicorn.run(app,host='127.0.0.1',port=8789)

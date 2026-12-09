"""Isolated academic UI checks; outline responses are synthetic and free."""
import os
import sys
import shutil
import json
from pathlib import Path
repo=Path(__file__).resolve().parents[1]
root=repo/'build'/'ppt-ui-reference'
data=root/'data'
data.mkdir(parents=True,exist_ok=True)
for name in ('accounts.json','local-session.json'):
    source=repo/'build'/'stats-ui-reference'/'data'/name
    if source.is_file() and not (data/name).exists():shutil.copyfile(source,data/name)
os.environ['PM_DATA_DIR']=str(data)
os.environ['PM_SKILLS_DIR']=str(data/'skills')
os.environ['PM_TEAM_PREWARM']='off'
sys.path.insert(0,str(repo))
from backend.main import app
from fastapi.responses import JSONResponse
import uvicorn
@app.middleware('http')
async def fixture(request,call_next):
    path=request.url.path
    if path=='/api/memory/entries':
        return JSONResponse({'items':[{'id':'synthetic-ppt-memory','text':'隔离界面验收素材：研究背景、方法说明与结论。','metadata':{'title':'合成研究素材'}}]})
    if path=='/api/ppt/outline' and request.method=='POST':
        payload=await request.json()
        (root/'outline-request.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
        return JSONResponse({'outline_id':'abcdef123456','outline':{'title':payload.get('title_hint') or '合成学术汇报','subtitle':'仅用于界面验收','theme':'ivory','sections':['合成章节'],'slides':[{'title':title,'core':'合成素材说明，仅核对编辑及步骤流程。','layout':'bullets','section':'合成章节'} for title in ['研究背景','方法说明','总结与展望']],'illustration_limit':0,'illustration_mode':'fixed'},'selected_images':[]})
    if path=='/api/ppt/list':
        if (root/'history-failure.flag').exists():return JSONResponse({'detail':'合成验收：历史暂不可用'},status_code=503)
        if (root/'history-items.flag').exists():return JSONResponse({'items':[{'id':f'synthetic-{i}','title':f'合成历史作品 {i+1}','status':'failed','scenario_label':'文献汇报','page_count':3,'created_at':'2026-12-07','can_resume':False,'has_pptx':False} for i in range(4)]})
    return await call_next(request)
if __name__=='__main__':uvicorn.run(app,host='127.0.0.1',port=8789)

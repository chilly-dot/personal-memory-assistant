"""Synthetic UI fixtures only; never used by the ordinary app entry point."""
import os
import sys
import shutil
import asyncio
from pathlib import Path
repo=Path(__file__).resolve().parents[1]
root=repo/'build'/'aihot-ui-reference'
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
TITLES=['Anthropic 发布 Claude 系列：Artifacts 工作流演示（合成验收）','ECC 密码安全研究论文：验证与复现（合成验收）','OpenAI 产品发布与开发者工具（合成验收）','AI 行业生态与投资动态（合成验收）','DeepSeek 模型能力说明（合成验收）','工作流产品上线 <img src=x onerror=alert(1)>（安全验收文本）']
ITEMS=[dict(title=title,url=f'https://aihot.news/items/synthetic-{i}',original='https://example.com/synthetic',story='https://aihot.news/stories/synthetic',source='界面合成样本，非真实新闻',category='industry' if i<4 else 'tip',time=f'12-06 {14-i:02d}:32',summary='本条为界面验收合成内容，用于检查标题排版、摘要阅读、主题筛选与展开来源。实际资讯由 AIHOT 接口返回，请在原文中核对。',reason='仅用于验证推荐理由、来源链接和键盘展开功能。') for i,title in enumerate(TITLES)]
@app.middleware('http')
async def fixture(request,call_next):
    if request.url.path.startswith('/api/aihot/'):
        if (root/'api-failure.flag').exists():return JSONResponse({'detail':'合成验收：资讯源暂不可用'},status_code=503)
        mode=request.query_params.get('window') or request.url.path.rsplit('/',1)[-1]
        await asyncio.sleep(.25 if mode=='7d' else .05)
        return JSONResponse({'title':'合成数据 UI 验收 · '+mode,'items':[] if (root/'api-empty.flag').exists() else ITEMS})
    return await call_next(request)
if __name__=='__main__':uvicorn.run(app,host='127.0.0.1',port=8789)

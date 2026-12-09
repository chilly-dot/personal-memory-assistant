"""Isolated UI verification; no model configuration or daily account records."""
import os
import sys
import shutil
from pathlib import Path
repo=Path(__file__).resolve().parents[1]
data=repo/'build'/'career-ui-reference'/'data'
data.mkdir(parents=True,exist_ok=True)
for name in ('accounts.json','local-session.json'):
    target=data/name
    source=repo/'build'/'stats-ui-reference'/'data'/name
    if source.is_file() and not target.exists():
        shutil.copyfile(source,target)
os.environ['PM_DATA_DIR']=str(data)
os.environ['PM_SKILLS_DIR']=str(data/'skills')
os.environ['PM_TEAM_PREWARM']='off'
sys.path.insert(0,str(repo))
from backend.main import app
import uvicorn
if __name__=='__main__':
    uvicorn.run(app,host='127.0.0.1',port=8789)

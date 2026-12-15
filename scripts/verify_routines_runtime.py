"""Read-only runtime check for fourth-round deployment, without secrets or user text."""
import hashlib,http.cookiejar,json,sys,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.version import BUILD
opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def get(path):
 with opener.open('http://127.0.0.1:8000'+path,timeout=10) as response:return json.load(response)
health=get('/health');session=get('/api/auth/session');assert session['authenticated']
info=get('/api/system/info');settings=get('/api/settings');templates=get('/api/routines/templates');runs=get('/api/routines/runs')
assert info['build']['id']==health['build_id']==BUILD['id'];assert len([t for t in templates['items'] if t.get('builtin')])==3
assert settings['llm']['api_key'] and settings['ai_controls']['max_cost']<=8
files=['backend/routines.py','backend/api/routines.py','backend/conversation_agent.py','backend/api/conversation_agent.py','backend/api/backup.py','frontend/components/routines.js','frontend/components/routine-model.js','frontend/routines.css']
result={'build':info['build'],'health':'ok','routine_templates_endpoint':'ok','routine_runs_endpoint':'ok','model':settings['llm']['model'],
        'model_key_preserved':True,'max_task_cost':settings['ai_controls']['max_cost'],
        'source_fingerprints':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in files}}
(ROOT/'build/routines-round4/final-manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in result.items() if k!='source_fingerprints'},ensure_ascii=False))

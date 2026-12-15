"""Read-only development service verification; no credentials or user text in output."""
import hashlib,http.cookiejar,json,sys,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.version import BUILD
opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def get(path):
 with opener.open('http://127.0.0.1:8000'+path,timeout=10) as response:return json.load(response)
health=get('/health');session=get('/api/auth/session');assert session['authenticated']
info=get('/api/system/info');cap=get('/api/conversation-agent/capabilities');settings=get('/api/settings');goals=get('/api/goals')
assert info['build']['id']==health['build_id']==BUILD['id']
assert {'list_goals','read_goal'}<=set(cap['tools'])
assert settings['llm']['api_key'] and settings['ai_controls']['max_cost']<=8
paths=['backend/goals.py','backend/api/goals.py','backend/conversation_agent.py','backend/api/backup.py','frontend/components/goals.js','frontend/components/goal-model.js','frontend/goals.css']
result={'build':info['build'],'health':'ok','goals_endpoint':'ok','goal_tools_registered':True,'stream_protocol':cap['stream_protocol'],
        'model':settings['llm']['model'],'model_key_preserved':True,'max_task_cost':settings['ai_controls']['max_cost'],
        'source_fingerprints':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths}}
(ROOT/'build/goals-round3/final-manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in result.items() if k!='source_fingerprints'},ensure_ascii=False))

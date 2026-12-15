"""Read-only local dev runtime verification. Never print credentials or user records."""
import hashlib,http.cookiejar,json,sys,urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.version import BUILD

opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def get(path):
 with opener.open('http://127.0.0.1:8000'+path,timeout=10) as response:return json.load(response)
health=get('/health');session=get('/api/auth/session')
assert session['authenticated'],'local service needs user login'
info=get('/api/system/info');cap=get('/api/conversation-agent/capabilities');prefs=get('/api/memory/preferences');settings=get('/api/settings')
assert health['build_id']==BUILD['id']==info['build']['id'],'running source differs'
assert cap['stream_protocol']==2 and cap['start_receipts']==1
assert settings['ai_controls']['max_cost']<=8
assert settings['llm']['api_key'],'configured model key missing'
paths=['backend/memory/evolution.py','backend/preferences.py','backend/api/knowledge.py','frontend/components/memory-correction.js','frontend/components/preferences.js','frontend/memory-evolution.css']
manifest={'build':info['build'],'health':'ok','preferences_endpoint':'ok','stream_protocol':cap['stream_protocol'],'start_receipts':cap['start_receipts'],
 'model':settings['llm']['model'],'model_key_preserved':True,'max_task_cost':settings['ai_controls']['max_cost'],
 'fingerprints':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths}}
out=ROOT/'build/memory-round2/final-manifest.json';out.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in manifest.items() if k!='fingerprints'},ensure_ascii=False))

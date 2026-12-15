"""Check the current local runtime without printing credentials or user records."""
import hashlib,http.cookiejar,json,sys,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.version import BUILD
opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def get(path):
 with opener.open('http://127.0.0.1:8000'+path,timeout=10) as response:return json.load(response)
health=get('/health');session=get('/api/auth/session');assert session['authenticated']
info=get('/api/system/info');settings=get('/api/settings');capabilities=get('/api/conversation-agent/capabilities');history=get('/api/conversation-history/status')
assert info['build']['id']==health['build_id']==BUILD['id'];assert {'search_conversation_history','read_conversation_message'}<=set(capabilities['tools'])
assert settings['llm']['api_key'] and settings['ai_controls']['max_cost']<=8
files=['backend/conversation_history.py','backend/api/conversation_history.py','backend/conversation_agent.py','backend/job_agent.py','backend/agent_start_requests.py','backend/agent_documents.py','backend/document_evidence.py','backend/ai_quality.py','backend/llm/prompts.py','frontend/components/conversation-history.js','frontend/conversation-history.css']
result={'build':info['build'],'health':'ok','history_endpoint':'ok','history_tools':'ok','model':settings['llm']['model'],'model_key_preserved':True,'max_task_cost':settings['ai_controls']['max_cost'],'source_fingerprints':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in files}}
(ROOT/'build/history-memory/final-manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in result.items() if k!='source_fingerprints'},ensure_ascii=False))

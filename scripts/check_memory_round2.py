"""Isolated browser acceptance for correction, preferences and responsive shell."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/memory-round2';OUT.mkdir(parents=True,exist_ok=True)
prefix=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','memory-'+uuid.uuid4().hex[:8],'--executable-path',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe','--json'];checks=[]
def run(*args):
 with (OUT/'browser-out.json').open('w',encoding='utf-8') as out,(OUT/'browser-err.txt').open('w',encoding='utf-8') as err:subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=75)
 value=json.loads((OUT/'browser-out.json').read_text('utf-8'))
 if not value['success']:raise RuntimeError(value.get('error'))
 return value['data']
def js(code):return run('eval',code).get('result')
def check(name,value):
 checks.append({'name':name,'passed':bool(value)});(OUT/'browser-results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
 if not value:raise AssertionError(name)
 print(name,flush=True)
def api(path,method='GET',body=None):
 options={'method':method}
 if body is not None:options.update(headers={'Content-Type':'application/json'},body=json.dumps(body,ensure_ascii=False))
 return js(f'fetch({json.dumps(path)},{json.dumps(options)}).then(async r=>{{const d=await r.json();if(!r.ok)throw Error(JSON.stringify(d));return d;}})')
def click(selector):run('click',selector)
def screenshot(name):
 run('wait','--fn','[...document.querySelectorAll(".view:not([hidden]) .panel")].every(el=>el.getAnimations().every(a=>a.playState!=="running"))')
 run('wait','--fn','document.querySelectorAll(".toast").length===0')
 run('screenshot',str(OUT/name))
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory(prefix='memory-ui-',dir=ROOT/'build') as folder:
 env={**os.environ,'PM_APP_HOME':folder,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
 with (OUT/'browser-server.log').open('w',encoding='utf-8') as log:
  server=subprocess.Popen([sys.executable,'-m','uvicorn','scripts.qa_memory_round2_server:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
  try:
   deadline=time.monotonic()+90
   while True:
    try:urllib.request.urlopen(host+'/api/auth/session',timeout=1).close();break
    except Exception:
     if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('isolated QA unavailable')
     time.sleep(.2)
   urllib.request.urlopen(urllib.request.Request(host+'/api/auth/register',data=b'{"username":"MemoryUISynthetic","password":"synthetic-password"}',headers={'Content-Type':'application/json'})).close()
   run('set','viewport','1440','900');navigate(run,host)
   run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll');run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');click('.daily-reminder-confirm');run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")')
   run('wait','--fn','document.querySelector("#chat-mode-hint").textContent.includes("自动执行")&&!document.querySelector("#chat-input").disabled')
   item=api('/api/memory/entry','POST',{'text':'每周健身四次','title':'健身安排','category':'other'})
   todo=api('/api/todos','POST',{'title':'健身安排','notes':'人工训练说明','priority':'high','priority_mode':'manual'})
   api('/api/qa/memory/link','POST',{'todo_id':todo['id'],'memory_id':item['id']})
   click('.side-item[data-view=library]');run('wait','.mem-card[data-id="'+item['id']+'"]');click('.mem-card[data-id="'+item['id']+'"]')
   run('wait','--fn','document.querySelector("#memory-drawer").getAnimations().every(a=>a.playState!=="running")');click('.memory-correction summary');run('wait','.memory-correction details[open]');run('fill','[data-correction] [name=text]','每周健身三次');run('fill','[data-correction] [name=reason]','训练安排改变');run('scrollintoview','[data-correction] button[type=submit]');click('[data-correction] button[type=submit]');run('wait','[data-apply-correction]')
   check('preview keeps current fact and all todo choices unchecked',api('/api/memory/entries')[0]['text']=='每周健身四次' and js('document.querySelectorAll("[data-choose-todo]:checked").length===0'))
   run('fill','[data-correction] [name=reason]','训练安排改变，确认');check('changing correction invalidates the old preview',js('!document.querySelector("[data-apply-correction]")'))
   run('scrollintoview','[data-correction] button[type=submit]');click('[data-correction] button[type=submit]');run('wait','[data-apply-correction]')
   run('scrollintoview','[data-choose-todo]');click('[data-choose-todo]');run('fill','[data-todo-notes]','人工确认：每周三次，保留强度');screenshot('correction-1440.png')
   run('set','viewport','390','844');check('correction drawer fits mobile width',js('document.documentElement.scrollWidth<=innerWidth+1&&document.querySelector("#memory-drawer").getBoundingClientRect().width<=innerWidth'));screenshot('correction-390.png');run('set','viewport','1440','900');run('scrollintoview','[data-apply-correction]');click('[data-apply-correction]')
   run('wait','--fn','!document.querySelector("[data-correction-preview] [data-apply-correction]")&&document.querySelector("#memory-drawer").textContent.includes("每周健身三次")')
   updated=api('/api/todos/item/'+todo['id'])
   check('selected todo preserves manual priority and saves reviewed notes',updated['notes']=='人工确认：每周三次，保留强度' and updated['priority']=='high' and updated['priority_mode']=='manual')
   check('history keeps the old exact statement',js('document.querySelector("#memory-drawer").textContent.includes("每周健身四次")'))
   click('#memory-drawer [data-act=close]');run('wait','.mem-card .memory-version-badge');check('versioned cards are labeled and excluded from drag merge',js('(()=>{const c=document.querySelector(".mem-card");return c.textContent.includes("当前有效")&&!c.draggable&&!c.querySelector("[data-memory-merge]");})()'))
   click('.side-item[data-view=settings]');click('[data-sblock=preferences]');run('wait','--fn','document.querySelector("[data-preference-status]").textContent.includes("共 0 条")')
   run('fill','#preference-settings [name=text]','先给结论，再解释关键原因');click('#preference-settings button[type=submit]');run('wait','.preference-card')
   check('preference creation uses real account API',len(api('/api/memory/preferences')['items'])==1)
   click('[data-pref-edit]');run('fill','#preference-settings [name=text]','先给结论，使用中文');click('#preference-settings button[type=submit]');run('wait','--fn','document.querySelector(".preference-card strong").textContent==="先给结论，使用中文"')
   screenshot('preferences-1440.png')
   for width,height in [(1024,768),(768,1024),(390,844)]:
    run('set','viewport',str(width),str(height));check(f'preferences fit {width}px without horizontal overflow',js('document.documentElement.scrollWidth<=innerWidth+1'))
   screenshot('preferences-390.png');run('set','viewport','1440','900')
   click('.side-item[data-view=chat]');run('fill','#chat-input','你好，合成检查偏好');click('#chat-send');run('wait','.preference-use');run('wait','--fn','document.querySelector(".msg.assistant[data-streaming=false]")!==null')
   check('real agent loop exposes selected preference snapshot',js('document.querySelector(".preference-use").textContent.includes("先给结论，使用中文")'))
   click('.preference-use summary');click('[data-open-preferences]');run('wait','--fn','!document.querySelector("#preference-settings").hidden')
   click('[data-pref-toggle]');run('wait','--fn','document.querySelector(".preference-card").textContent.includes("已停用")')
   check('disabled preference persists after reload',api('/api/memory/preferences')['items'][0]['metadata']['preference']['enabled'] is False)
   click('.side-item[data-view=chat]');run('fill','#chat-input','这次简短一点');click('#chat-send');run('wait','--fn','document.querySelectorAll(".msg.assistant[data-streaming=false]").length>=2')
   task=api('/api/conversation-agent/tasks')['tasks'][0];latest=api('/api/conversation-agent/tasks/'+task['id'])
   check('disabled preference absent from next request and temporary instruction not learned',latest.get('applied_preferences')==[] and len(api('/api/memory/preferences')['items'])==1)
   click('.side-item[data-view=settings]');click('[data-sblock=preferences]');click('[data-pref-delete]');run('wait','--fn','!document.querySelector(".preference-card")')
   check('deleted preference is recoverable in recycle bin',any(r['kind']=='memory' for r in api('/api/recycle-bin')['items']))
   # The shell rectangles do not change between feature tabs.
   sizes=[]
   for view in ('library','todos','stats','settings'):
    click('.side-item[data-view='+view+']');sizes.append(js('(()=>{const b=document.querySelector("#main-content")||document.querySelector("main");const r=b.getBoundingClientRect();return [r.x,r.y,r.width,r.height];})()'))
   check('shared shell stays the same size across tabs',all(s==sizes[0] for s in sizes))
   check('no paid model transport calls in browser validation',api('/api/diagnostics/ai-usage')['requests']==0)
   print(json.dumps({'checks':len(checks),'passed':sum(r['passed'] for r in checks)}),flush=True)
  except Exception:
   try:run('screenshot',str(OUT/'failure.png'));(OUT/'failure.json').write_text(json.dumps(run('snapshot','-i'),ensure_ascii=False),encoding='utf-8')
   except Exception:pass
   raise
  finally:
   try:run('close')
   finally:subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)

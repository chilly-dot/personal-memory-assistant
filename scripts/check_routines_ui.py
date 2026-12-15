"""Isolated real Chromium acceptance for routine templates, runs and weekly reviews."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/routines-round4';OUT.mkdir(parents=True,exist_ok=True)
prefix=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','routines-'+uuid.uuid4().hex[:8],'--executable-path',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe','--json'];checks=[]
def run(*args):
 with (OUT/'browser-out.json').open('w',encoding='utf-8') as out,(OUT/'browser-err.txt').open('w',encoding='utf-8') as err:subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=75)
 value=json.loads((OUT/'browser-out.json').read_text('utf-8'))
 if not value['success']:raise RuntimeError(value.get('error'))
 return value['data']
def js(code):return run('eval',code).get('result')
def click(selector):run('scrollintoview',selector);run('click',selector)
def api(path,method='GET',body=None):
 opts={'method':method}
 if body is not None:opts.update(headers={'Content-Type':'application/json'},body=json.dumps(body,ensure_ascii=False))
 return js(f'fetch({json.dumps(path)},{json.dumps(opts)}).then(async r=>{{const j=await r.json();if(!r.ok)throw Error(JSON.stringify(j));return j;}})')
def check(name,value):
 checks.append({'name':name,'passed':bool(value)});(OUT/'browser-results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
 if not value:raise AssertionError(name)
 print(name,flush=True)
def wait_text(selector,text):run('wait','--fn',f'document.querySelector({json.dumps(selector)})?.textContent.includes({json.dumps(text)})')
def screenshot(name):
 run('wait','--fn','document.querySelectorAll(".toast").length===0&&[...document.querySelectorAll(".view:not([hidden]) .panel")].every(el=>el.getAnimations().every(a=>a.playState!=="running"))')
 run('screenshot',str(OUT/name))
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory(prefix='routine-ui-',dir=ROOT/'build') as folder:
 env={**os.environ,'PM_APP_HOME':folder,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
 with (OUT/'browser-server.log').open('w',encoding='utf-8') as log:
  server=subprocess.Popen([sys.executable,'-m','uvicorn','scripts.qa_routines_server:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
  try:
   deadline=time.monotonic()+90
   while True:
    try:urllib.request.urlopen(host+'/api/auth/session',timeout=1).close();break
    except Exception:
     if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('isolated QA unavailable')
     time.sleep(.2)
   urllib.request.urlopen(urllib.request.Request(host+'/api/auth/register',data=b'{"username":"RoutineUISynthetic","password":"synthetic-password"}',headers={'Content-Type':'application/json'})).close()
   run('set','viewport','1440','900');navigate(run,host)
   run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll');run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');click('.daily-reminder-confirm');run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")');run('wait','--fn','!document.querySelector("#chat-input").disabled')
   click('.sidebar .brand');run('wait','[data-open-view=routines]');click('[data-open-view=routines]');run('wait','.routine-card')
   templates=api('/api/routines/templates')['items'];morning=next(r for r in templates if r['name']=='晨间安排')
   check('routine entry reuses shell without another sidebar item',js('location.hash==="#routines"&&!document.querySelector(".side-item[data-view=routines]")'))
   click('[data-routine-preview-id="'+morning['id']+'"]');run('wait','[data-routine-execute]')
   check('preview does not create runs or launch AI',api('/api/routines/runs')['items']==[] and api('/api/qa/routines/state')['model_calls']==0)
   api('/api/qa/routines/state','POST',{'drop_start':True});click('[data-routine-execute]');wait_text('[data-routine-status]','响应丢失')
   check('lost local execution response retains exactly one record',len(api('/api/routines/runs')['items'])==1)
   click('[data-routine-resume]');run('wait','[data-run-id]');wait_text('[data-run-detail]','步骤已执行')
   check('retry original execution does not duplicate or run AI',len(api('/api/routines/runs')['items'])==1 and api('/api/qa/routines/state')['model_calls']==0)
   before=len(api('/api/routines/runs')['items']);reload_url=host+'/?qa_reload='+uuid.uuid4().hex+'#routines';run('open',reload_url);run('wait','--fn','location.href==='+json.dumps(reload_url)+'&&!!window.pmAccount&&!document.querySelector("#view-routines").hidden&&document.querySelectorAll(".routine-card").length>=3');check('refresh never automatically replays a routine',len(api('/api/routines/runs')['items'])==before)
   day=js('document.querySelector("[data-routine-day]").value')
   todo=api('/api/todos','POST',{'title':'合成周复盘事项'});api('/api/todos/'+todo['id']+'/complete','POST',{})
   food=api('/api/diet/foods','POST',{'name':'合成午餐','basis':'serving','kcal':500.0})
   draft=api('/api/diet/drafts','POST',{'day':day,'meal':'lunch','items':[{'food_id':food['id'],'amount':1.0,'unit':'serving'}]})
   api('/api/diet/drafts/'+draft['id']+'/confirm','POST',{'expected_revision':draft['revision']})
   click('[data-routine-tab=review]');wait_text('[data-review-content]','过去7天')
   review=api('/api/routines/review?end='+day);check('review uses confirmed records and preserves missing nutrition and weight',review['completed_todos']==1 and review['diet_recorded_days']==1 and review['nutrition']['kcal']==500 and review['nutrition']['protein_g'] is None and review['measured_weight_change'] is None)
   screenshot('review-1440.png')
   for width,height in [(1024,768),(768,1024),(390,844)]:
    run('set','viewport',str(width),str(height));check(f'routine review fits {width}px without overflow',js('document.documentElement.scrollWidth<=innerWidth+1'))
   screenshot('review-390.png');run('set','viewport','1440','900');click('[data-routine-tab=templates]');click('[data-routine-new]')
   run('fill','.routine-editor [name=name]','我的AI日常流程');run('fill','.routine-editor [name=description]','<script>window.routineAttack=true</script>保留为文字用途说明')
   click('[data-step-add]');run('select','[data-editor-step]:last-child [data-step-kind]','assistant');run('fill','[data-editor-step]:last-child textarea','先核对已有记录，只生成一段可审阅说明。')
   click('[data-template-close]');click('[data-routine-new]');click('[data-editor-drafts=routine]');run('wait','.recycle-dialog[open]');click('.recycle-dialog [data-draft-restore]')
   check('no-code editor restores ordered step draft',js('document.querySelector(".routine-editor [name=name]").value==="我的AI日常流程"&&document.querySelectorAll("[data-editor-step]").length===2'))
   click('.routine-editor button[type=submit]');run('wait','--fn','!document.querySelector(".routine-editor[open]")');wait_text('[data-template-cards]','我的AI日常流程')
   custom=next(r for r in api('/api/routines/templates')['items'] if r['name']=='我的AI日常流程')
   check('template descriptions are escaped rather than executed',js('window.routineAttack!==true&&!document.querySelector(".routine-card script")'))
   click('[data-routine-preview-id="'+custom['id']+'"]');run('wait','[data-routine-execute]');click('[data-routine-execute]');run('wait','[data-run-ai]')
   current=api('/api/routines/runs')['items'][0];rid=current['id']
   check('saving AI template execution leaves model step waiting for explicit launch',api('/api/qa/routines/state')['model_calls']==0 and api('/api/routines/runs/'+rid)['steps'][-1]['status']=='ready')
   click('[data-run-ai]');wait_text('[data-run-detail]','需要补充信息')
   detail=api('/api/routines/runs/'+rid);child=detail['steps'][-1]['child_task_id'];task=api('/api/conversation-agent/tasks/'+child);budget=task['ai_budget']['id']
   check('explicit AI launch shares a fixed budget no higher than 8 CNY',task['budget_locked'] is True and task['ai_budget']['limits']['max_cost']<=8 and detail['status']=='waiting_input')
   api('/api/routines/runs/'+rid+'/assistant','POST',{});check('rechecking AI launch never creates a second task',len(api('/api/conversation-agent/tasks')['tasks'])==1)
   screenshot('routine-history-1440.png');api('/api/qa/routines/state','POST',{'mode':'finish'});click('[data-routine-task]');run('wait','#chat-agent-answer');run('fill','#chat-agent-answer textarea','按现有记录继续生成说明');click('#chat-agent-answer button[type=submit]');run('wait','--fn','document.querySelector("#chat-agent-task")?.textContent.includes("已回复")')
   task=api('/api/conversation-agent/tasks/'+child);check('manual continue preserves the original routine budget',task['ai_budget']['id']==budget and task['ai_budget']['limits']['max_cost']<=8)
   js('window.switchView("routines")');click('[data-routine-tab=history]');run('wait','[data-run-id="'+rid+'"]');click('[data-run-id="'+rid+'"]');wait_text('[data-run-detail]','合成流程回复')
   check('execution record follows the original task result',api('/api/routines/runs/'+rid)['status']=='completed')
   markdown=js('fetch("/api/routines/runs/'+rid+'/export").then(r=>r.text())');check('run export includes recorded results',isinstance(markdown,str) and '我的AI日常流程' in markdown and '合成流程回复' in markdown)
   dims=[]
   for tab in ('templates','history','review'):
    click('[data-routine-tab='+tab+']');dims.append(js('(()=>{const r=document.querySelector(".app-main").getBoundingClientRect();return [r.x,r.y,r.width,r.height];})()'))
   check('routine tabs keep the same outer layout size',all(v==dims[0] for v in dims))
   check('synthetic model bypasses all paid transport',api('/api/diagnostics/ai-usage')['requests']==0)
   print(json.dumps({'checks':len(checks),'passed':sum(r['passed'] for r in checks)}),flush=True)
  except Exception:
   try:
    tasks=api('/api/conversation-agent/tasks')['tasks'];details=[api('/api/conversation-agent/tasks/'+t['id']) for t in tasks];(OUT/'failure-tasks.json').write_text(json.dumps(details,ensure_ascii=False,indent=2),encoding='utf-8')
   except Exception:pass
   try:run('screenshot',str(OUT/'failure.png'));(OUT/'failure.json').write_text(json.dumps(run('snapshot','-i'),ensure_ascii=False),encoding='utf-8')
   except Exception:pass
   raise
  finally:
   try:run('close')
   finally:subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)

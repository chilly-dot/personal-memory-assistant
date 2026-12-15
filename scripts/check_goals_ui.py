"""Real Chromium goal UX, evidence changes, receipt recovery and responsive checks."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/goals-round3';OUT.mkdir(parents=True,exist_ok=True)
prefix=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','goals-'+uuid.uuid4().hex[:8],'--executable-path',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe','--json'];checks=[]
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
with tempfile.TemporaryDirectory(prefix='goal-ui-',dir=ROOT/'build') as folder:
 env={**os.environ,'PM_APP_HOME':folder,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
 with (OUT/'browser-server.log').open('w',encoding='utf-8') as log:
  server=subprocess.Popen([sys.executable,'-m','uvicorn','scripts.qa_goals_server:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
  try:
   deadline=time.monotonic()+90
   while True:
    try:urllib.request.urlopen(host+'/api/auth/session',timeout=1).close();break
    except Exception:
     if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('isolated QA unavailable')
     time.sleep(.2)
   urllib.request.urlopen(urllib.request.Request(host+'/api/auth/register',data=b'{"username":"GoalUISynthetic","password":"synthetic-password"}',headers={'Content-Type':'application/json'})).close()
   run('set','viewport','1440','900');navigate(run,host)
   run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll');run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');click('.daily-reminder-confirm');run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")');run('wait','--fn','!document.querySelector("#chat-input").disabled')
   click('.sidebar .brand');run('wait','[data-open-view=goals]');click('[data-open-view=goals]');run('wait','[data-goal-list-new]')
   check('goals accessible from daily overview without an extra sidebar tab',js('!document.querySelector(".side-item[data-view=goals]")&&location.hash==="#goals"'))
   api('/api/qa/goals/fault','POST',{'drop_create':True});click('[data-goal-new]');run('fill','.goal-dialog [name=title]','完成论文初稿');run('fill','.goal-dialog [name=description]','核对实验与引用，提交可审阅初稿');click('.goal-dialog button[type=submit]');wait_text('[data-goal-editor-status]','响应丢失')
   check('lost create response preserves original goal and exposes recovery',len(api('/api/goals')['items'])==1)
   click('[data-goal-close]');click('[data-goal-resume]');run('wait','.goal-detail h2');wait_text('[data-goals-status]','1 个目标')
   g=api('/api/goals')['items'][0];gid=g['id']
   check('explicit original retry creates no duplicate goal',len(api('/api/goals')['items'])==1 and js('document.querySelector(".goal-recovery").hidden'))
   check('empty linked evidence does not fabricate progress or actions',api('/api/goals/'+gid)['progress']['ratio'] is None and not api('/api/goals/'+gid)['actions'])
   memory=api('/api/memory/entry','POST',{'title':'论文计划','text':'我正在准备论文初稿，需要核对实验对照和引用。<script>window.goalAttack=true</script>','category':'other'})
   click('.goal-link-picker summary');run('fill','[data-link-search] [name=q]','论文');click('[data-link-search] button[type=submit]');run('wait','[data-link-kind=memory]');click('[data-link-kind=memory]');run('wait','[data-action-draft]')
   check('linking current evidence yields an editable suggestion with no implicit todo',len(api('/api/goals/'+gid)['actions'])==1 and len(api('/api/todos?status=all'))==0)
   check('source markup is displayed as text and cannot execute',js('window.goalAttack!==true&&!document.querySelector(".goal-evidence script")&&document.querySelector(".goal-evidence").textContent.includes("<script>")'))
   click('[data-action-draft]');run('fill','[data-goal-action-form] [name=notes]','人工确认：先核对实验对照，再检查引用');click('[data-action-cancel]');click('[data-action-draft]');check('cancelled action editor restores the user draft',js('document.querySelector("[data-goal-action-form] [name=notes]").value.includes("人工确认")'))
   api('/api/memory/entry/'+memory['id'],'PUT',{'text':'我已更新论文初稿安排，需要先补充一组实验。','expected_updated_at':memory['updated_at']})
   click('[data-goal-action-form] button[type=submit]');wait_text('[data-action-status]','依据已变化')
   check('stale evidence blocks creating the reviewed action',len(api('/api/todos?status=all'))==0)
   click('[data-action-cancel]');click('[data-goal-forget]');run('dialog','accept');click('[data-goal-refresh]');run('wait','[data-action-draft]');click('[data-action-draft]');click('[data-goal-action-form] button[type=submit]');run('wait','--fn','document.querySelector(".goal-progress")?.textContent.includes("0 / 1")')
   todos=api('/api/todos?status=all');check('confirmed next step creates exactly one linked todo',len(todos)==1 and api('/api/goals/'+gid)['goal']['links'][-1]['id']==todos[0]['id'])
   screenshot('goals-1440.png')
   for width,height in [(1024,768),(768,1024),(390,844)]:
    run('set','viewport',str(width),str(height));check(f'goal workspace fits {width}px',js('document.documentElement.scrollWidth<=innerWidth+1'))
   screenshot('goals-390.png');run('set','viewport','1440','900')
   click('[data-edit-goal]');run('fill','.goal-dialog [name=description]','未保存但需要保留的目标草稿');click('[data-goal-close]');click('[data-edit-goal]');click('[data-editor-drafts=goal]');run('wait','.recycle-dialog[open]');click('.recycle-dialog [data-draft-restore]');check('goal editor retains unsaved draft through close and restore',js('document.querySelector(".goal-dialog [name=description]").value.includes("未保存但需要保留")'));click('[data-goal-close]')
   api('/api/todos/'+todos[0]['id']+'/complete','POST',{});click('[data-goal-refresh]');wait_text('.goal-progress','1 / 1')
   check('completed linked todo never auto-completes the goal',api('/api/goals/'+gid)['goal']['status']=='active')
   click('[data-edit-goal]');run('select','.goal-dialog [name=status]','archived');click('.goal-dialog button[type=submit]');run('wait','[data-goal-list-new]');click('[data-goal-archived]');run('wait','.goal-list-item');check('archived goals remain explicitly recoverable',api('/api/goals?include_archived=true')['items'][0]['status']=='archived')
   sizes=[]
   for view in ('goals','library','todos','stats'):
    if view=='goals':js('window.switchView("goals")')
    else:click('.side-item[data-view='+view+']')
    sizes.append(js('(()=>{const r=document.querySelector(".app-main").getBoundingClientRect();return [r.x,r.y,r.width,r.height];})()'))
   check('shared shell dimensions stay stable between goals and existing modules',all(v==sizes[0] for v in sizes))
   check('synthetic validation uses no paid transport',api('/api/diagnostics/ai-usage')['requests']==0)
   print(json.dumps({'checks':len(checks),'passed':sum(r['passed'] for r in checks)}),flush=True)
  except Exception:
   try:run('screenshot',str(OUT/'failure.png'));(OUT/'failure.json').write_text(json.dumps(run('snapshot','-i'),ensure_ascii=False),encoding='utf-8')
   except Exception:pass
   raise
  finally:
   try:run('close')
   finally:subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)

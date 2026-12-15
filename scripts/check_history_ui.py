"""Real Chrome + production history/agent paths with a synthetic model."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/history-memory';OUT.mkdir(parents=True,exist_ok=True)
prefix=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','history-'+uuid.uuid4().hex[:8],'--executable-path',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe','--json'];checks=[]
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
def screenshot(name):run('screenshot',str(OUT/name))
def query(text):run('fill','.history-query [name=query]',text);click('.history-query button[type=submit]');wait_text('[data-history-status]','返回')
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory(prefix='history-ui-',dir=ROOT/'build') as folder:
 env={**os.environ,'PM_APP_HOME':folder,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
 with (OUT/'browser-server.log').open('w',encoding='utf-8') as log:
  server=subprocess.Popen([sys.executable,'-m','uvicorn','scripts.qa_history_server:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
  try:
   deadline=time.monotonic()+90
   while True:
    try:urllib.request.urlopen(host+'/api/auth/session',timeout=1).close();break
    except Exception:
     if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('isolated QA unavailable')
     time.sleep(.2)
   urllib.request.urlopen(urllib.request.Request(host+'/api/auth/register',data=b'{"username":"HistoryUISynthetic","password":"synthetic-password"}',headers={'Content-Type':'application/json'})).close()
   run('set','viewport','1440','900');navigate(run,host);run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll');run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');click('.daily-reminder-confirm');run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")');run('wait','--fn','!document.querySelector("#chat-input").disabled')
   seed=api('/api/qa/history/seed','POST',{});before=js('(()=>{const r=document.querySelector(".app-main").getBoundingClientRect();return [r.x,r.y,r.width,r.height]})()')
   click('[data-history-open]');run('wait','.conversation-history-dialog[open]');wait_text('[data-history-status]','输入查询')
   check('opening history does not execute tasks or call models',len(api('/api/conversation-agent/tasks')['tasks'])==68 and api('/api/diagnostics/ai-usage')['requests']==0)
   click('[data-history-backfill]');wait_text('[data-history-status]','本批已补建');check('legacy migration is explicit and completes without model calls',api('/api/conversation-history/status')['pending_tasks']==0)
   query('膝盖不舒服');check('old middle passage is found after many unrelated turns',js('document.querySelector("[data-history-results]").textContent.includes("改成散步")'))
   click('[data-history-read]');wait_text('[data-history-status]','已读取原话');check('full original reader provides pagination rather than discarding tail',js('!!document.querySelector("[data-history-next]")'))
   click('[data-history-next]');wait_text('[data-history-original]','膝盖不舒服');check('reading later page keeps the exact conditional original',js('document.querySelector("[data-history-original]").textContent.includes("膝盖不舒服时改成散步")'))
   query('十项全能冠军');check('default lookup excludes assistant claims',js('!document.querySelector(".history-result")&&document.querySelector("[data-history-results]").textContent.includes("不代表过去一定没有说过")'))
   run('select','.history-query [name=role]','assistant');query('十项全能冠军');check('assistant lookup is explicitly labelled as non-user fact',js('document.querySelector(".history-result").textContent.includes("非用户事实")'))
   run('select','.history-query [name=role]','user');query('紫色健身档案');check('stored markup renders as escaped text',js('window.historyAttack!==true&&!document.querySelector("[data-history-results] img")&&document.querySelector("[data-history-results]").textContent.includes("<img")'))
   # Chrome's segmented native date control does not accept CLI text insertion.
   # Set its native value, assert it, then submit the actual UI form as usual.
   js('document.querySelector(".history-query [name=start_date]").value="2026-12-01"');check('native date filter has the intended value',js('document.querySelector(".history-query [name=start_date]").value==="2026-12-01"'));query('膝盖不舒服');check('record-date filtering excludes older original',js('!document.querySelector(".history-result")'));js('document.querySelector(".history-query [name=start_date]").value=""')
   query('膝盖不舒服');screenshot('history-1440.png')
   for width,height in [(1024,768),(768,1024),(390,844)]:
    run('set','viewport',str(width),str(height));check(f'history dialog fits {width}px viewport',js('(()=>{const d=document.querySelector(".conversation-history-dialog"),r=d.getBoundingClientRect();return r.x>=0&&r.right<=innerWidth+1&&d.scrollWidth<=d.clientWidth+1&&document.documentElement.scrollWidth<=innerWidth+1})()'))
   screenshot('history-390.png');click('[data-history-close]');run('set','viewport','1440','900');after=js('(()=>{const r=document.querySelector(".app-main").getBoundingClientRect();return [r.x,r.y,r.width,r.height]})()');check('closing history preserves shared page shell geometry',before==after)
   task=api('/api/conversation-agent/tasks','POST',{'text':'查一下之前说过膝盖不舒服时怎样安排健身？','request_id':uuid.uuid4().hex})
   deadline=time.monotonic()+45
   while True:
    final=api('/api/conversation-agent/tasks/'+task['id'])
    if final['status'] not in ('created','running') or time.monotonic()>deadline:break
    time.sleep(.15)
   (OUT/'synthetic-agent-result.json').write_text(json.dumps(final,ensure_ascii=False,indent=2),encoding='utf-8')
   check('main agent retrieves old message and returns a located quote',final['status']=='completed' and final['citations'][0]['locator']['type']=='conversation')
   js('window.dispatchEvent(new CustomEvent("pm-open-task",{detail:{id:'+json.dumps(task['id'])+'}}))');run('wait','[data-citation-id]');click('[data-citation-id]');wait_text('[data-citation-content]','原对话当前可查');check('answer source dialog verifies current original',js('document.querySelector("[data-citation-content]").textContent.includes("膝盖不舒服时改成散步")'))
   check('all acceptance scenarios incur zero paid transport',api('/api/diagnostics/ai-usage')['requests']==0)
   print(json.dumps({'checks':len(checks),'passed':sum(r['passed'] for r in checks)}),flush=True)
  except Exception:
   try:screenshot('failure.png');(OUT/'failure.json').write_text(json.dumps(run('snapshot','-i'),ensure_ascii=False),encoding='utf-8')
   except Exception:pass
   raise
  finally:
   try:run('close')
   finally:subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)

"""Real browser SSE/collapsible-reasoning QA with an isolated synthetic server."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/streamed-reply';OUT.mkdir(parents=True,exist_ok=True)
prefix=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','stream-'+uuid.uuid4().hex[:8],'--executable-path',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe','--json'];checks=[]
def run(*args):
    with (OUT/'out.json').open('w',encoding='utf-8') as out,(OUT/'err.txt').open('w',encoding='utf-8') as err:subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=60)
    data=json.loads((OUT/'out.json').read_text('utf-8'))
    if not data['success']:raise RuntimeError(data.get('error'))
    return data['data']
def js(code):return run('eval',code).get('result')
def check(name,value):
    checks.append({'name':name,'passed':bool(value)});(OUT/'results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not value:raise AssertionError(name)
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
def state(**value):urllib.request.urlopen(urllib.request.Request(host+'/qa/activity/state',data=json.dumps(value).encode(),headers={'Content-Type':'application/json'})).close()
with tempfile.TemporaryDirectory(prefix='stream-ui-',dir=ROOT/'build') as folder:
    env={**os.environ,'PM_APP_HOME':folder,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off'}
    with (OUT/'server.log').open('w',encoding='utf-8') as log:
        server=subprocess.Popen([sys.executable,'-m','uvicorn','scripts.qa_task_activity_server:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/api/auth/session',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline:raise RuntimeError('QA server unavailable')
                    time.sleep(.2)
            urllib.request.urlopen(urllib.request.Request(host+'/api/auth/register',data=b'{"username":"StreamSynthetic","password":"synthetic-password"}',headers={'Content-Type':'application/json'})).close()
            state(streaming=True,status='running');run('set','viewport','1440','900');navigate(run,host)
            run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll');run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');run('click','.daily-reminder-confirm')
            run('wait','--fn','document.querySelector("#chat-mode-hint").textContent.includes("自动执行")&&!document.querySelector("#chat-input").disabled')
            run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")')
            run('fill','#chat-input','合成流式回答');check('composer retains submitted input',js('document.querySelector("#chat-input").value==="合成流式回答"'))
            run('click','#chat-send');run('wait','.reply-thinking:not([hidden])')
            run('click','.reply-thinking summary');run('wait','--fn','document.querySelector(".reply-answer").textContent.includes("逐步到达")')
            check('answer arrives before task completes',js('document.querySelector(".msg.assistant").dataset.streaming==="true"'))
            check('user collapse persists across stream updates',js('!document.querySelector(".reply-thinking").open'))
            check('reasoning is text, not executable markup',js('!document.querySelector(".reply-reasoning script")&&document.querySelector(".reply-reasoning").textContent.includes("<script>")'))
            run('screenshot',str(OUT/'streaming-1440.png'));state(status='completed')
            run('wait','--fn','document.querySelector(".msg.assistant").dataset.streaming==="false"&&document.querySelector(".reply-answer").textContent.includes("合成回复")')
            check('validated final reply replaces preview in the same bubble',js('document.querySelectorAll("#chat-log .msg.assistant").length===1&&!document.querySelector(".reply-answer").textContent.includes("逐步到达")'))
            run('click','.reply-thinking summary');check('completed reasoning can be reopened',js('document.querySelector(".reply-thinking").open'))
            run('set','viewport','390','844');run('screenshot',str(OUT/'completed-390.png'))
            check('mobile reasoning and answer fit viewport',js('document.documentElement.scrollWidth<=innerWidth+1'))
            print(json.dumps({'checks':len(checks),'passed':sum(c['passed'] for c in checks)}))
        except Exception:
            try:run('screenshot',str(OUT/'failure.png'))
            except Exception:pass
            raise
        finally:
            try:run('close')
            finally:subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)

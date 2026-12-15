"""Real conversation UI with scripted server states; verify only current output animates."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from PIL import Image,ImageChops
from browser_navigation import navigate

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/assistant-avatar';OUT.mkdir(parents=True,exist_ok=True)
prefix=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','avatar-'+uuid.uuid4().hex[:8],'--executable-path',os.environ.get('PM_TEST_CHROME') or r'C:\Program Files\Google\Chrome\Application\chrome.exe','--json'];checks=[]
def run(*args):
    with (OUT/'cli-out.json').open('w',encoding='utf-8') as out,(OUT/'cli-err.txt').open('w',encoding='utf-8') as err:subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=45)
    result=json.loads((OUT/'cli-out.json').read_text('utf-8'))
    if not result['success']:raise RuntimeError(result.get('error'))
    return result['data']
def js(code):return run('eval',code).get('result')
def check(name,passed):
    checks.append({'name':name,'passed':bool(passed)});(OUT/'results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not passed:raise AssertionError(name)
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
def state(**data):urllib.request.urlopen(urllib.request.Request(host+'/qa/avatar',data=json.dumps(data).encode(),headers={'Content-Type':'application/json'})).close()
def refresh():
    opened=js('!!document.querySelector("#task-activity-dialog[open]")')
    if opened:
        run('click','#task-activity-dialog [data-activity-close]');run('wait','--fn','!!document.querySelector(".view-chat-grid #events-panel")')
    run('click','#chat-agent-refresh')
    if opened:run('click','#chat-activity-open');run('wait','#task-activity-dialog[open]')
with tempfile.TemporaryDirectory(prefix='assistant-avatar-',dir=ROOT/'build') as folder:
    env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_APP_HOME':folder,'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    with (OUT/'server.log').open('w',encoding='utf-8') as out:
        server=subprocess.Popen([sys.executable,str(ROOT/'scripts/qa_server.py'),'--port',str(port)],cwd=ROOT,env=env,stdout=out,stderr=out,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/health',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('QA server unavailable')
                    time.sleep(.1)
            urllib.request.urlopen(urllib.request.Request(host+'/qa/state',data=b'{"state":"avatar"}',headers={'Content-Type':'application/json'})).close()
            run('set','viewport','1440','960');navigate(run,host)
            run('wait','--fn','!document.querySelector("#chat-input").disabled&&document.querySelector("#chat-agent-unavailable").hidden')
            check('idle history retains the original static robot',js('getComputedStyle(document.querySelector(".msg.assistant .avatar")).backgroundImage.includes("11_cat_robot.png")'))
            run('fill','#chat-input','[合成]验证机器人动画');run('click','#chat-send')
            run('wait','--fn','document.querySelector("#chat-agent-task").dataset.assistantOutput==="active"')
            check('actual request starts the supplied GIF avatar',js('getComputedStyle(document.querySelector(".agent-output-pending"),"::before").backgroundImage.includes("robot-speaking.gif")'))
            check('historical replies do not animate with the current output',js('[...document.querySelectorAll(".msg.assistant .avatar")].every(e=>!getComputedStyle(e).backgroundImage.includes(".gif"))'))
            check('execution details remain collapsed while producing',js('document.querySelector("#chat-agent-process").hidden'))
            rect=js('(()=>{const r=document.querySelector(".agent-output-pending").getBoundingClientRect();return {x:r.left,y:r.top,width:r.width,height:r.height}})()')
            run('screenshot',str(OUT/'running-1440-a.png'))
            # A deliberate time offset samples different GIF frames, not app readiness.
            run('wait','450');run('screenshot',str(OUT/'running-1440-b.png'))
            box=(int(rect['x']),int(rect['y']),int(rect['x']+rect['width']),int(rect['y']+rect['height']))
            with Image.open(OUT/'running-1440-a.png') as a,Image.open(OUT/'running-1440-b.png') as b:
                check('rendered GIF changes pixels between sampled frames',ImageChops.difference(a.convert('RGB').crop(box),b.convert('RGB').crop(box)).getbbox() is not None)
            for status in ('waiting_input','waiting_approval','failed','paused','interrupted'):
                state(status=status);refresh()
                run('wait','--fn','document.querySelector("#chat-agent-task").dataset.assistantOutput==="idle"')
                check(status+' returns to static image',js('getComputedStyle(document.querySelector(".agent-reply"),"::before").backgroundImage.includes("11_cat_robot.png")'))
            state(status='running');refresh();run('wait','--fn','document.querySelector("#chat-agent-task").dataset.assistantOutput==="active"')
            state(network_failure=True);refresh()
            run('wait','--fn','!!document.querySelector("#chat-agent-update-error")')
            check('lost progress connection stops the active animation',js('document.querySelector("#chat-agent-task").dataset.assistantOutput==="idle"'))
            check('progress refresh failure preserves verified assistant capabilities',js('document.querySelector("#chat-agent-unavailable").hidden&&document.querySelector("#chat-agent-mode").checked'))
            state(network_failure=False);run('click','#chat-agent-update-error button')
            run('wait','--fn','document.querySelector("#chat-agent-task").dataset.assistantOutput==="active"')
            check('successful reconnection restores animation',js('getComputedStyle(document.querySelector(".agent-output-pending"),"::before").backgroundImage.includes(".gif")'))
            run('set','viewport','390','844');run('click','#chat-activity-open');run('wait','#task-activity-dialog[open]');run('screenshot',str(OUT/'running-390.png'))
            check('active avatar keeps narrow workspace within viewport',js('document.documentElement.scrollWidth<=innerWidth+1'))
            state(status='completed');refresh();run('wait','--fn','document.querySelector("#chat-agent-task").dataset.assistantOutput==="idle"')
            check('completed reply and history use static images',js('[...document.querySelectorAll(".msg.assistant .avatar")].every(e=>getComputedStyle(e).backgroundImage.includes("11_cat_robot.png"))'))
            run('screenshot',str(OUT/'completed-390.png'))
            state(status='running');refresh();run('wait','--fn','document.querySelector("#chat-agent-task").dataset.assistantOutput==="active"')
            run('click','[data-agent-action="cancel"]');run('wait','--fn','document.querySelector("#chat-agent-task").dataset.assistantOutput==="idle"')
            check('explicit stop leaves no active GIF state',js('!document.querySelector("[data-assistant-output=active]")'))
            check('animation fixture has no paid model configuration',js('fetch("/api/settings").then(r=>r.json()).then(d=>!d.llm.api_key)'))
            print(json.dumps({'checks':len(checks),'passed':sum(c['passed'] for c in checks)}))
        finally:
            try:run('close')
            finally:
                subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
                try:server.wait(timeout=10)
                except subprocess.TimeoutExpired:server.kill();server.wait(timeout=10)

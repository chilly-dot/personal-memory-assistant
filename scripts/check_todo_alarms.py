"""Actual todo/alarm APIs and UI; synthetic data, frozen server clock, mocked speaker."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/todo-alarms';OUT.mkdir(exist_ok=True)
binary=os.environ.get('PM_AGENT_BROWSER') or str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe')
chrome=os.environ.get('PM_TEST_CHROME') or r'C:\Program Files\Google\Chrome\Application\chrome.exe'
prefix=[binary,'--session','todo-alarm-'+uuid.uuid4().hex[:8],'--executable-path',chrome,'--json'];checks=[]
def run(*args):
    with (OUT/'cli-out.json').open('w',encoding='utf-8') as out,(OUT/'cli-err.txt').open('w',encoding='utf-8') as err:subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=45)
    result=json.loads((OUT/'cli-out.json').read_text(encoding='utf-8'))
    if not result['success']:raise RuntimeError(result.get('error'))
    return result['data']
def js(code):return run('eval',code).get('result')
def check(name,value):
    checks.append({'name':name,'passed':bool(value)});(OUT/'ui-results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not value:raise AssertionError(name)
def poll():
    js('window.pmCheckTodoAlarms();true');run('wait','--fn','!!document.querySelector(".todo-alarm-dialog[open]")')
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory(prefix='todo-alarm-ui-',dir=ROOT/'build') as folder:
    home=Path(folder);env={**os.environ,'PM_DATA_DIR':str(home/'data'),'PM_APP_HOME':str(home),'PM_SKILLS_DIR':str(home/'skills'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    with (OUT/'server.log').open('w',encoding='utf-8') as log:
        server=subprocess.Popen([sys.executable,str(ROOT/'scripts/qa_server.py'),'--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/health',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('QA host unavailable')
                    time.sleep(.1)
            urllib.request.urlopen(urllib.request.Request(host+'/qa/state',data=b'{"state":"alarm"}',headers={'Content-Type':'application/json'})).close()
            run('set','viewport','1440','960');navigate(run,host)
            # Exercise the actual WebAudio graph code without playing into the user's speakers.
            js('''window.__beeps=0;window.AudioContext=class{state='suspended';currentTime=0;destination={};resume(){this.state='running';return Promise.resolve()}createOscillator(){window.__beeps++;return {frequency:{value:0},connect(){},start(){},stop(){}}}createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){}}}};true''')
            run('click','[data-view="todos"]');run('fill','#todo-title','[合成]考试报名');run('fill','#todo-due','2026-11-20T17:00')
            run('fill','#todo-time-points','报名截止 | 2026-11-20T15:00\n考试开始 | 2026-11-22T09:00')
            js('const due=document.querySelector("#todo-due");due.value="2026-11-20T17:00";due.dispatchEvent(new Event("input",{bubbles:true}));due.dispatchEvent(new Event("change",{bubbles:true}));true')
            check('deadline form uses a valid native datetime value',js('document.querySelector("#todo-due").value==="2026-11-20T17:00"&&document.querySelector("#todo-due").checkValidity()'))
            run('click','#todo-save');poll()
            run('wait','--fn','document.querySelectorAll("#todo-list .todo-card").length===1')
            item=js('fetch("/api/todos").then(r=>r.json()).then(rows=>rows[0])')
            pending=js('fetch("/api/todos/alarms/poll",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"}).then(r=>r.json())')
            (OUT/'pending.json').write_text(json.dumps({'todo':item,'alarms':pending},ensure_ascii=False,indent=2),encoding='utf-8')
            run('screenshot',str(OUT/'initial.png'))
            check('actual form saves auto critical priority and multiple time points',item['priority']=='critical' and item['priority_mode']=='auto' and len(item['time_points'])==2)
            check('daily agenda includes the independent key time',js('fetch("/api/todos/reminders").then(r=>r.json()).then(d=>d.due_today.some(i=>i.time_label==="报名截止"))'))
            check('time stages coalesce to three current alerts',js('document.querySelectorAll(".todo-alarm-dialog .alarm-row").length===3'))
            run('press','Escape');check('Escape cannot dismiss critical alarms',js('document.querySelector(".todo-alarm-dialog").open'))
            check('no snooze for critical alarms',js('!document.querySelector("[data-alarm-snooze]")'))
            check('WebAudio graph is invoked after interaction',js('window.__beeps>=3'))
            check('view-to-end gates acknowledge when necessary',js('(()=>{const d=document.querySelector(".todo-alarm-dialog"),s=d.querySelector(".todo-alarm-scroll");return d.querySelector("[data-alarm-ack]").disabled===(s.scrollHeight>s.clientHeight+3)})()'))
            js('const s=document.querySelector(".todo-alarm-scroll");s.scrollTop=s.scrollHeight;s.dispatchEvent(new Event("scroll"));true')
            run('click','[data-alarm-ack]');run('wait','--fn','!document.querySelector(".todo-alarm-dialog")')
            check('acknowledge preserves actual unfinished todo',js('fetch("/api/todos").then(r=>r.json()).then(a=>a.length===1&&a[0].status==="pending")'))
            run('click','[data-action="edit"]');run('select','#todo-priority','low');run('click','#todo-save')
            run('wait','--fn','document.querySelector("#todo-list").textContent.includes("手动锁定")')
            check('manual correction records a private learning example',js('fetch("/api/todos/intelligence/preferences").then(r=>r.json()).then(d=>d.examples[0]?.after==="low")'))
            run('click','[data-action="edit"]');run('select','#todo-priority','auto');run('fill','#todo-time-points','报名截止 | 2026-11-20T14:00\n考试开始 | 2026-11-22T09:00');run('click','#todo-save');poll()
            check('changing a key time invalidates old acknowledgement',js('document.querySelector(".todo-alarm-dialog").textContent.includes("14:00")'))
            run('screenshot',str(OUT/'ui-1440.png'));run('set','viewport','390','844')
            check('alarm dialog fits mobile viewport',js('(()=>{const r=document.querySelector(".todo-alarm-dialog").getBoundingClientRect();return r.x>=0&&r.right<=innerWidth&&r.bottom<=innerHeight&&document.documentElement.scrollWidth<=innerWidth+1})()'))
            run('screenshot',str(OUT/'ui-390.png'))
            js(f'fetch("/api/todos/{item["id"]}/complete",{{method:"POST"}}).then(r=>r.json())');js('window.pmCheckTodoAlarms();true');run('wait','--fn','!document.querySelector(".todo-alarm-dialog")')
            check('completing the actual task cancels obsolete alerts',js('fetch("/api/todos/alarms/poll",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"}).then(r=>r.json()).then(d=>d.total===0)'))
            js('fetch("/api/todos",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({title:"[合成]取快递",due_at:"2026-11-20T15:00",priority:"low",priority_mode:"manual"})}).then(r=>r.json())');poll()
            check('ordinary alarms offer explicit ten-minute snooze',js('!!document.querySelector("[data-alarm-snooze]")'))
            run('click','[data-alarm-snooze]');run('wait','--fn','!document.querySelector(".todo-alarm-dialog")')
            navigate(run,host);run('wait','--fn','!!window.pmCheckTodoAlarms');js('window.pmCheckTodoAlarms();true')
            check('reload keeps acknowledgements and snooze persisted',js('fetch("/api/todos/alarms/poll",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"}).then(r=>r.json()).then(d=>d.total===0)'))
            run('click','[data-view="todos"]')
            run('fill','#todo-title','[合成]报名冲突核对')
            run('fill','#todo-notes','报名截止：2026年12月8日10:00；报名截止：2026年12月9日10:00')
            run('click','#todo-save')
            run('wait','--fn','!!document.querySelector(".todo-time-warnings")')
            check('conflicting dates display a visible confirmation warning',js('document.querySelector(".todo-time-warnings").textContent.includes("核对")'))
            conflict=js('fetch("/api/todos").then(r=>r.json()).then(a=>a.find(t=>t.title==="[合成]报名冲突核对"))')
            check('conflicting dates do not silently create a guessed alarm',not conflict['time_points'] and bool(conflict['time_warnings']))
            js('document.querySelector(".todo-time-warnings").scrollIntoView({block:"center"});true')
            check('time warning is reachable in the narrow workspace',js('(()=>{const r=document.querySelector(".todo-time-warnings").getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight})()'))
            run('screenshot',str(OUT/'time-warning-390.png'))
            run('click',f'[data-id="{conflict["id"]}"] [data-action="edit"]')
            run('fill','#todo-time-points','报名截止 | 2026-12-09T10:00')
            run('click','#todo-save')
            run('wait','--fn','!document.querySelector(".todo-time-warnings")')
            check('explicit date correction clears the warning and persists',js('fetch("/api/todos").then(r=>r.json()).then(a=>{const t=a.find(t=>t.title==="[合成]报名冲突核对");return t.time_points.length===1&&t.time_points[0].at==="2026-12-09T10:00"&&!t.time_warnings.length})'))
            check('no paid model was configured in the synthetic account',js('fetch("/api/settings").then(r=>r.json()).then(d=>!d.llm?.api_key)'))
            print(json.dumps({'checks':len(checks),'passed':sum(c['passed'] for c in checks),'speaker':'mocked WebAudio graph; no hardware audibility claim'},ensure_ascii=False))
        finally:
            try:run('close')
            finally:
                server.terminate()
                try:server.wait(timeout=10)
                except subprocess.TimeoutExpired:server.kill();server.wait(timeout=10)

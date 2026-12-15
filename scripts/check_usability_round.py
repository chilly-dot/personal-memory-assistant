"""Real browser, real SQLite and one deliberately lost create response."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/usability-round';OUT.mkdir(parents=True,exist_ok=True)
prefix=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','usability-'+uuid.uuid4().hex[:8],'--executable-path',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe','--json']
checks=[]
def run(*args):
    with (OUT/'cli-out.json').open('w',encoding='utf-8') as out,(OUT/'cli-err.txt').open('w',encoding='utf-8') as err:subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=60)
    value=json.loads((OUT/'cli-out.json').read_text('utf-8'))
    if not value['success']:raise RuntimeError(value.get('error'))
    return value['data']
def js(code):return run('eval',code).get('result')
def check(name,passed):
    checks.append({'name':name,'passed':bool(passed)});(OUT/'results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not passed:raise AssertionError(name)
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
host=f'http://127.0.0.1:{port}'
def fault(**value):urllib.request.urlopen(urllib.request.Request(host+'/qa/usability/fault',data=json.dumps(value).encode(),headers={'Content-Type':'application/json'})).close()
with tempfile.TemporaryDirectory(prefix='usability-',dir=ROOT/'build') as folder:
    env={**os.environ,'PM_APP_HOME':folder,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    with (OUT/'server.log').open('w',encoding='utf-8') as log:
        server=subprocess.Popen([sys.executable,'-m','uvicorn','scripts.qa_usability_server:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/api/auth/session',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('QA server unavailable')
                    time.sleep(.2)
            urllib.request.urlopen(urllib.request.Request(host+'/api/auth/register',data=b'{"username":"UsabilitySynthetic","password":"synthetic-password"}',headers={'Content-Type':'application/json'})).close()
            run('set','viewport','1440','960');navigate(run,host)
            run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll')
            run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');run('click','.daily-reminder-confirm')
            run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")')
            for width,height in [(1280,600),(1024,600),(800,600),(1440,800),(390,844)]:
                run('set','viewport',str(width),str(height))
                for view in ['help','settings','todos']:
                    run('click',f'.side-item[data-view={view}]')
                    run('wait','--fn',f'document.body.dataset.view==={json.dumps(view)}')
                    check(f'{width}x{height} {view} reachable by click',js('document.documentElement.scrollWidth<=innerWidth+1'))
                run('screenshot',str(OUT/f'todos-{width}-{height}.png'))
            run('set','viewport','1280','800')
            run('fill','#todo-title','合成：响应丢失恢复');run('fill','#todo-notes','仅测试数据')
            fault(drop_create=True)
            js('window.qaTodoSubmit=0;document.querySelector("#todo-form").addEventListener("submit",()=>window.qaTodoSubmit++,{capture:true})')
            run('click','#todo-save')
            state=js('({submitted:window.qaTodoSubmit,inert:document.querySelector("#todo-form").inert,valid:document.querySelector("#todo-form").checkValidity()})')
            check('save button submits the form',state['submitted']==1)
            check('form locks during in-flight save',state['inert'])
            run('wait','--fn','!document.querySelector(".todo-save-recovery").hidden&&!document.querySelector("#todo-form").inert')
            check('committed todo exists once despite failure response',js('fetch("/api/todos?status=all").then(r=>r.json()).then(a=>a.length===1)'))
            navigate(run,host);run('wait','--fn','!!document.querySelector(".todo-save-recovery")')
            run('click','.side-item[data-view=todos]');run('wait','[data-todo-recover]')
            check('reload keeps pending receipt without auto replay',js('fetch("/api/todos?status=all").then(r=>r.json()).then(a=>a.length===1)'))
            run('fill','#todo-title','尚未提交的新标题');run('click','[data-todo-recover]')
            run('wait','--fn','document.querySelector(".todo-save-recovery").hidden')
            check('explicit recovery preserves one original todo',js('fetch("/api/todos?status=all").then(r=>r.json()).then(a=>a.length===1&&a[0].title==="合成：响应丢失恢复")'))
            check('recovery preserves current unsent form',js('document.querySelector("#todo-title").value==="尚未提交的新标题"'))
            run('screenshot',str(OUT/'recovered-1280.png'))
            fault(old_backend=True);run('click','#todo-save')
            run('wait','--fn','!document.querySelector("#todo-form").inert&&document.body.textContent.includes("重启")')
            check('old backend rejects new create before mutation',js('fetch("/api/todos?status=all").then(r=>r.json()).then(a=>a.length===1)'))
            check('unsupported backend leaves no ambiguous receipt',js('!window.pmStorage.getItem("todo-create-intent-v1")'))
            fault(old_backend=False)
            # Clear only this synthetic unsent editor through its normal reset.
            run('fill','#todo-title','');js('window.pmMarkClean?.(document.querySelector("#todo-form"))')
            run('click','.side-item[data-view=chat]');fault(fail_list=True);run('click','.side-item[data-view=todos]')
            run('wait','[data-todo-empty=retry]');run('click','[data-todo-empty=retry]')
            run('wait','--fn','!!document.querySelector(".todo-card")')
            check('list read failure has working retry action',True)
            before=json.load(urllib.request.urlopen(host+'/qa/usability/counts'))['list_requests']
            js('window.qaSearchReads=0;window.qaOriginalFetch=window.fetch;window.fetch=async(...args)=>{const r=await window.qaOriginalFetch(...args);const u=new URL(args[0] instanceof Request?args[0].url:args[0],location.href);if(u.pathname==="/api/todos"&&u.searchParams.get("q")==="合成：响应")window.qaSearchReads++;return r;}')
            js('(()=>{const e=document.querySelector("#todo-search");for(const v of ["合","合成","合成：","合成：响","合成：响应"]){e.value=v;e.dispatchEvent(new Event("input",{bubbles:true}));}})()')
            run('wait','--fn','window.qaSearchReads===1&&document.querySelector("#todo-list").getAttribute("aria-busy")!=="true"')
            after=json.load(urllib.request.urlopen(host+'/qa/usability/counts'))['list_requests']
            (OUT/'search-metrics.json').write_text(json.dumps({'input_events':5,'requests_before':before,'requests_after':after,'requests_for_burst':after-before},indent=2))
            check('five rapid search edits issue one list request',after-before==1)
            bg=js('({hidden:getComputedStyle(document.querySelector("#threeui-bg")).display==="none",resources:performance.getEntriesByType("resource").filter(r=>r.name.includes("/assets/vendor/threeui.mjs")).length,canvases:document.querySelector("#threeui-bg").querySelectorAll("canvas,iframe").length})')
            check('hidden backdrop makes no heavy bundle request',bg['hidden'] and bg['resources']==0 and bg['canvases']==0)
            (OUT/'background-metrics.json').write_text(json.dumps({**bg,'avoided_bundle_source_bytes':(ROOT/'frontend/assets/vendor/threeui.mjs').stat().st_size},indent=2))
            print(json.dumps({'checks':len(checks),'passed':sum(r['passed'] for r in checks)}))
        except Exception:
            try:run('screenshot',str(OUT/'failure.png'));(OUT/'failure.json').write_text(json.dumps(run('snapshot','-i'),ensure_ascii=False),encoding='utf-8')
            except Exception:pass
            raise
        finally:
            try:run('close')
            finally:
                subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
                try:server.wait(timeout=10)
                except subprocess.TimeoutExpired:server.kill();server.wait(timeout=10)

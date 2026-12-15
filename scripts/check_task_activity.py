"""Real Chrome/settings backend with synthetic task and model-readiness fixtures. No paid calls."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/task-activity';OUT.mkdir(parents=True,exist_ok=True)
prefix=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','activity-'+uuid.uuid4().hex[:8],'--executable-path',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe','--json'];checks=[]
def run(*args):
    with (OUT/'cli-out.json').open('w',encoding='utf-8') as out,(OUT/'cli-err.txt').open('w',encoding='utf-8') as err:subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=60)
    value=json.loads((OUT/'cli-out.json').read_text('utf-8'))
    if not value['success']:raise RuntimeError(value.get('error'))
    return value['data']
def js(code):return run('eval',code).get('result')
def api(path,method='GET',body=None):
    options={'method':method}
    if body is not None:options.update(headers={'Content-Type':'application/json'},body=json.dumps(body,ensure_ascii=False))
    return js(f'fetch({json.dumps(path)},{json.dumps(options)}).then(async r=>{{const d=await r.json();if(!r.ok)throw Error(JSON.stringify(d));return d;}})')
def check(name,value):
    checks.append({'name':name,'passed':bool(value)});(OUT/'results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not value:raise AssertionError(name)
def view(name):
    run('click',f'.side-item[data-view={name}]');run('wait','--fn',f'document.body.dataset.view==={json.dumps(name)}')
def refresh():run('click','#chat-agent-refresh')
def frame():return js('(()=>{const result={};for(const selector of [".sidebar",".main-col"]){const r=document.querySelector(selector).getBoundingClientRect();for(const key of ["x","y","width","height"])result[selector+key]=r[key];}return result;})()')
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
host=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory(prefix='activity-qa-',dir=ROOT/'build') as folder:
    env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_APP_HOME':folder,'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    with (OUT/'server.log').open('w',encoding='utf-8') as log:
        server=subprocess.Popen([sys.executable,'-m','uvicorn','scripts.qa_task_activity_server:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/api/auth/session',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('QA server unavailable')
                    time.sleep(.2)
            urllib.request.urlopen(urllib.request.Request(host+'/api/auth/register',data=b'{"username":"ActivitySynthetic","password":"synthetic-password"}',headers={'Content-Type':'application/json'})).close()
            run('set','viewport','1920','1080');navigate(run,host)
            run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll');run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');run('click','.daily-reminder-confirm');run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")')
            view('settings');run('wait','--fn','document.querySelector("#settings-form").elements.embed_provider.value==="api"')
            run('fill','[name=embed_base_url]','https://synthetic.invalid/v1');run('fill','[name=embed_model]','synthetic-remote');run('fill','[name=embed_api_key]','synthetic-key-only')
            run('select','[name=embed_provider]','local-e5');run('wait','--fn','document.querySelector("#embed-local-status").textContent.includes("尚未准备")')
            check('local mode hides credentials while preserving unsaved remote fields',js('document.querySelector("#embed-remote-fields").hidden&&!document.querySelector("#embed-local-info").hidden&&document.querySelector("[name=embed_model]").value==="synthetic-remote"'))
            check('local test wording avoids remote connectivity claim',js('document.querySelector("#test_embed").textContent==="测试本地模型"'))
            api('/qa/activity/state','POST',{'ready':True});run('click','#embed-local-refresh');run('wait','--fn','document.querySelector("#embed-local-status").textContent.includes("文件和运行依赖已准备")')
            check('prepared files do not claim a successful inference',js('!document.querySelector("#embed-local-status").textContent.includes("推理通过")'))
            run('click','#test_embed');run('wait','--fn','!document.querySelector("#test_embed").disabled')
            check('local probe sends provider only, without retained remote credentials',api('/qa/activity/state')['probe']=={'provider':'local-e5'})
            run('click','#settings-form button[type=submit]');run('wait','--fn','!window.pmHasUnsaved(document.querySelector("#settings-form"))')
            saved=api('/api/settings')['embedding'];check('saving local mode keeps remote configuration for a later switch',saved['provider']=='local-e5' and saved['model']=='synthetic-remote' and bool(saved['api_key']))
            js('document.querySelector("#embedding-settings").scrollIntoView({block:"start"})');run('screenshot',str(OUT/'embedding-local-1920.png'))
            run('select','[name=embed_provider]','api');check('switching back exposes original remote model',js('!document.querySelector("#embed-remote-fields").hidden&&document.querySelector("#embed-local-info").hidden&&document.querySelector("[name=embed_model]").value==="synthetic-remote"'))
            run('select','[name=embed_provider]','local-e5');run('click','#settings-form button[type=submit]');run('wait','--fn','!window.pmHasUnsaved(document.querySelector("#settings-form"))')
            view('chat');run('wait','--fn','document.querySelector("#chat-agent-unavailable").hidden')
            run('fill','#chat-input','合成：查看今天的安排');run('click','#chat-send');run('wait','--fn','document.querySelector(".chat-log").textContent.includes("合成回复")')
            check('assistant reply stays in chat with task workspace outside conversation',js('!document.querySelector(".chat-main #chat-agent-task")&&document.querySelector("#events-panel #chat-agent-task")&&document.querySelectorAll(".chat-log .msg.assistant").length===1'))
            check('generic ready outcome card removed',js('!document.querySelector(".agent-outcome")'))
            run('click','[data-agent-process]');run('wait','#chat-agent-process:not([hidden])')
            check('task details retain execution record download',js('!!document.querySelector("#chat-agent-process a[download]")'))
            run('click','[data-agent-process]')
            run('click','[data-task-feedback]');run('wait','dialog[open] [data-close]');check('task feedback remains reachable',js('document.querySelector("dialog[open]").textContent.includes("反馈这次任务")'));run('click','dialog[open] [data-close]')
            run('click','#activity-events-tab');check('events tab retains memory filters and timeline',js('!document.querySelector("#activity-events-pane").hidden&&document.querySelectorAll("#event-filters button").length===5'))
            run('click','#activity-task-tab');run('screenshot',str(OUT/'chat-1920.png'))
            api('/qa/activity/state','POST',{'status':'waiting_approval'});refresh();run('wait','[data-todo-field=title]');run('fill','[data-todo-field=title]','核对后修改的合成标题');run('click','[data-agent-action=approve]');run('wait','--fn','!document.querySelector("#chat-agent-task .agent-answer")')
            approved=api('/qa/activity/state')['approval'];check('sidebar confirmation submits edited arguments',approved['approve'] and approved['arguments']['title']=='核对后修改的合成标题')
            api('/qa/activity/state','POST',{'status':'waiting_input'});refresh();run('wait','#chat-agent-answer');check('input-required state retains continue form',js('document.querySelector("#chat-agent-answer textarea").required'))
            dimensions=[]
            for width,height in [(1440,900),(1280,720),(1024,600),(390,844)]:
                run('set','viewport',str(width),str(height));run('wait','--fn',f'innerWidth==={width}')
                before=frame();view('settings');after=frame();dimensions.append(max(abs(before[k]-after[k]) for k in before));view('chat')
                check(f'{width}px chat and settings have no horizontal overflow',js('document.documentElement.scrollWidth<=innerWidth+1'))
                if width<=1100:
                    run('click','#chat-activity-open');run('wait','#task-activity-dialog[open]');run('wait','--fn','getComputedStyle(document.querySelector("#task-activity-dialog #events-panel")).opacity==="1"')
                    check(f'{width}px task drawer fits and retains continue form',js('(()=>{const r=document.querySelector("#task-activity-dialog").getBoundingClientRect();return r.left>=0&&r.right<=innerWidth+1&&r.top>=0&&r.bottom<=innerHeight+1&&!!document.querySelector("#task-activity-dialog #chat-agent-answer");})()'))
                    run('screenshot',str(OUT/f'task-drawer-{width}.png'));run('press','Escape');run('wait','--fn','!document.querySelector("#task-activity-dialog[open]")&&!!document.querySelector(".view-chat-grid #chat-agent-task")&&document.activeElement.id==="chat-activity-open"')
                    check(f'{width}px closing drawer returns task DOM to sidebar',js('!!document.querySelector(".view-chat-grid #chat-agent-task")&&document.activeElement.id==="chat-activity-open"'))
                run('screenshot',str(OUT/f'chat-{width}.png'))
            check('sidebar and main shell stay stable between chat and settings',max(dimensions)<=1)
            (OUT/'layout.json').write_text(json.dumps({'shell_max_delta_px':max(dimensions),'viewports':[[1440,900],[1280,720],[1024,600],[390,844]]}),encoding='utf-8')
            api('/qa/activity/state','POST',{'status':'waiting_approval'});refresh();run('wait','--fn','!!document.querySelector("#chat-agent-task [data-todo-field=title]")')
            run('click','#chat-activity-open');run('wait','#task-activity-dialog[open]');run('fill','[data-todo-field=notes]','手机端合成长说明。'*80)
            run('click','[data-agent-action=approve]');run('wait','--fn','!document.querySelector("#chat-agent-task .agent-answer")')
            check('390px approval controls remain reachable and submit long notes',api('/qa/activity/state')['approval']['arguments']['notes']=='手机端合成长说明。'*80)
            run('set','viewport','1440','900');run('wait','--fn','!document.querySelector("#task-activity-dialog[open]")&&!!document.querySelector(".view-chat-grid #chat-agent-task")')
            check('resizing open mobile drawer restores desktop sidebar',js('!!document.querySelector("#events-panel [data-agent-process]")'))
            check('UI fixture validation makes zero model calls',api('/api/diagnostics/ai-usage')['requests']==0)
            print(json.dumps({'checks':len(checks),'passed':sum(c['passed'] for c in checks)}))
        except Exception:
            try:run('screenshot',str(OUT/'failure.png'));(OUT/'failure.json').write_text(json.dumps(run('snapshot','-i'),ensure_ascii=False),encoding='utf-8')
            except Exception:pass
            raise
        finally:
            try:run('close')
            finally:subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)

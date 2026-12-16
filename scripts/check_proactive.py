"""Browser QA of evidence, user confirmation, settings and soft dismissal using actual APIs."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/proactive-ui';OUT.mkdir(parents=True,exist_ok=True)
binary=str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe')
prefix=[binary,'--session','proactive-'+uuid.uuid4().hex[:8],'--executable-path',os.environ.get('PM_TEST_CHROME') or r'C:\Program Files\Google\Chrome\Application\chrome.exe','--json']
checks=[]

def run(*args):
    with (OUT/'cli-out.json').open('w',encoding='utf-8') as out,(OUT/'cli-err.txt').open('w',encoding='utf-8') as err:subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=45)
    result=json.loads((OUT/'cli-out.json').read_text('utf-8'))
    if not result['success']:raise RuntimeError(result.get('error'))
    return result['data']

def js(code):return run('eval',code).get('result')

def card_click(selector):
    # Scroll the nested card list as a user must before clicking a lower card.
    js('document.querySelector('+json.dumps(selector)+').scrollIntoView({block:"nearest"});true')
    return run('click',selector)

def dismiss_dialog():
    run('press','Escape')
    # Native dialog close events run in a later browser task. Wait for the
    # application's close handler to remove the dialog before checking effects
    # or interacting with the cards behind it; never retry the Escape action.
    run('wait','--fn','!document.querySelector(".proactive-dialog")')


def check(name,passed):
    checks.append({'name':name,'passed':bool(passed)})
    (OUT/'results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not passed:raise AssertionError(name)

with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory(prefix='proactive-ui-',dir=ROOT/'build') as folder:
    env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_APP_HOME':folder,'PM_SKILLS_DIR':str(Path(folder)/'skills'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    with (OUT/'server.log').open('w',encoding='utf-8') as out:
        server=subprocess.Popen([sys.executable,str(ROOT/'scripts/qa_server.py'),'--port',str(port)],cwd=ROOT,env=env,stdout=out,stderr=out,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/health',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('QA server unavailable')
                    time.sleep(.1)
            urllib.request.urlopen(urllib.request.Request(host+'/qa/state',data=b'{"state":"proactive"}',headers={'Content-Type':'application/json'})).close()
            run('set','viewport','1440','960');navigate(run,host)
            run('wait','--fn','document.querySelectorAll(".proactive-card").length===2')
            data=js('fetch("/api/suggestions").then(r=>r.json())')
            project=next(c for c in data['items'] if c['kind']=='suggestion');mood=next(c for c in data['items'] if c['kind']=='encouragement')
            check('actual soft cards show a project suggestion and one encouragement',len(data['items'])==2)
            check('checks do not create personal todos',js('fetch("/api/todos").then(r=>r.json()).then(a=>a.length===0)'))
            run('fill','#chat-input','保留未发送的项目想法')
            js('window.pmCheckSuggestions();true')
            check('background checking preserves chat draft and focus',js('document.querySelector("#chat-input").value==="保留未发送的项目想法"&&document.activeElement.id==="chat-input"'))
            run('screenshot',str(OUT/'cards-1440.png'))
            card_click(f'[data-suggestion-evidence="{project["id"]}"]')
            run('wait','--fn','!!document.querySelector(".proactive-dialog[open] blockquote")')
            check('evidence contains recent work and matching past experience',js('document.querySelectorAll(".proactive-evidence").length===2&&document.querySelector(".proactive-dialog").textContent.includes("漏召回")'))
            dismiss_dialog();check('evidence can be dismissed without acknowledgement',js('!document.querySelector(".proactive-dialog")'))
            run('set','viewport','390','844')
            check('cards stay inside narrow workspace',js('document.documentElement.scrollWidth<=innerWidth+1'))
            run('screenshot',str(OUT/'cards-390.png'))
            card_click(f'[data-suggestion-draft="{project["id"]}"]')
            run('wait','--fn','!!document.querySelector(".proactive-dialog[open] form")')
            check('draft alone performs no write',js('fetch("/api/todos").then(r=>r.json()).then(a=>a.length===0)'))
            check('confirmation dialog fits narrow viewport',js('(()=>{const r=document.querySelector(".proactive-dialog").getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight})()'))
            run('screenshot',str(OUT/'confirm-390.png'))
            dismiss_dialog()
            check('cancelled confirmation creates no todo',js('fetch("/api/todos").then(r=>r.json()).then(a=>a.length===0)'))
            card_click(f'[data-suggestion-draft="{project["id"]}"]')
            run('fill','.proactive-dialog input[name="title"]','[合成]建立RAG固定评测集')
            run('click','.proactive-dialog [type="submit"]')
            run('wait','--fn','!document.querySelector(".proactive-dialog")')
            check('explicit confirmation creates exactly one real todo',js('fetch("/api/todos").then(r=>r.json()).then(a=>a.length===1&&a[0].title==="[合成]建立RAG固定评测集")'))
            card_click(f'[data-suggestion-dismiss="{mood["id"]}"]')
            run('wait','--fn','document.querySelector("#proactive-region").hidden')
            check('dismissed encouragement hides without forcing acknowledgement',js('document.querySelector("#proactive-region").hidden'))
            navigate(run,host)
            run('wait','--fn','!!window.pmCheckSuggestions');js('window.pmCheckSuggestions();true')
            check('reloading does not reintroduce dismissed suggestions',js('fetch("/api/suggestions").then(r=>r.json()).then(d=>d.items.length===0)'))
            run('click','[data-view="settings"]');run('click','[data-sblock="proactive"]')
            run('wait','--fn','!document.querySelector("[data-block=proactive]").hidden')
            run('click','#proactive-settings-form [name="suggestions_enabled"]')
            run('click','#proactive-settings-form [type="submit"]')
            run('wait','--fn','fetch("/api/suggestions/settings").then(r=>r.json()).then(d=>!d.suggestions_enabled)')
            check('settings switches are independent and persist',js('fetch("/api/suggestions/settings").then(r=>r.json()).then(d=>d.suggestions_enabled===false&&d.encouragement_enabled===true)'))
            check('no paid model configuration in browser fixtures',js('fetch("/api/settings").then(r=>r.json()).then(d=>!d.llm.api_key)'))
            print(json.dumps({'checks':len(checks),'passed':sum(c['passed'] for c in checks),'output':str(OUT)}))
        finally:
            try:run('close')
            finally:
                server.terminate()
                try:server.wait(timeout=10)
                except subprocess.TimeoutExpired:server.kill();server.wait(timeout=10)

"""Review the chat reference skin with synthetic history and isolated local data."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/chat-reference'
OUT.mkdir(parents=True,exist_ok=True)
binary=os.environ.get('PM_AGENT_BROWSER') or str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe')
chrome=os.environ.get('PM_TEST_CHROME') or r'C:\Program Files\Google\Chrome\Application\chrome.exe'
prefix=[binary,'--session','chat-reference-'+uuid.uuid4().hex[:8],'--executable-path',chrome,'--json']
checks=[]

def run(*args):
    # Windows daemon children can inherit pipes; files avoid waiting for a daemon EOF.
    with (OUT/'cli-out.json').open('w',encoding='utf-8') as out,(OUT/'cli-err.txt').open('w',encoding='utf-8') as err:
        subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=45)
    result=json.loads((OUT/'cli-out.json').read_text(encoding='utf-8'))
    if not result['success']:raise RuntimeError(result.get('error'))
    return result['data']

def js(code):return run('eval',code).get('result')

def check(name,value):
    checks.append({'name':name,'passed':bool(value)})
    (OUT/'results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not value:raise AssertionError(name)

with socket.socket() as sock:
    sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory(prefix='chat-reference-',dir=ROOT/'build') as folder:
    home=Path(folder)
    env={**os.environ,'PM_DATA_DIR':str(home/'data'),'PM_SKILLS_DIR':str(home/'skills'),'PM_APP_HOME':str(home),'PM_TEAM_PREWARM':'off'}
    with (OUT/'server.log').open('w',encoding='utf-8') as log:
        server=subprocess.Popen([sys.executable,str(ROOT/'scripts/qa_server.py'),'--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+30
            while True:
                try:urllib.request.urlopen(host+'/health',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('QA host unavailable')
                    time.sleep(.1)
            urllib.request.urlopen(urllib.request.Request(host+'/qa/state',data=b'{"state":"chat-reference"}',headers={'Content-Type':'application/json'})).close()
            run('set','viewport','1730','909');navigate(run,host)
            run('wait','--fn','document.querySelectorAll("#chat-log .msg").length===3 && document.querySelectorAll("#event-list li").length===10')
            check('restored history hides empty onboarding and suggestions',js('!document.querySelector("#chat-log .chat-empty")&&document.querySelector("#chat-suggest").hidden'))
            js('window.__filePickerOpened=0;document.querySelector("#chat-file").click=()=>window.__filePickerOpened++;true')
            run('focus','.chat-attach-btn');run('press','Enter')
            check('attachment picker supports keyboard',js('window.__filePickerOpened===1'))
            js('document.querySelector("#chat-file").disabled=true;true');run('press','Enter')
            check('disabled attachment picker does not open',js('window.__filePickerOpened===1'))
            js('document.querySelector("#chat-file").disabled=false;document.activeElement.blur();true')
            for width,height in ((1730,909),(1440,960),(1280,800),(1024,768),(768,1024),(390,844)):
                run('set','viewport',str(width),str(height))
                js('document.querySelector(".chat-main").scrollTop=99999;true')
                check(f'{width}: no page overflow',js('document.documentElement.scrollWidth<=innerWidth+1'))
                check(f'{width}: input and send remain inside viewport',js('["#chat-input","#chat-send",".chat-attach-btn"].every(s=>{const r=document.querySelector(s).getBoundingClientRect();return r.width>20&&r.left>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1})'))
                check(f'{width}: long bubbles contained',js('[...document.querySelectorAll(".msg .bubble")].every(e=>e.scrollWidth<=e.clientWidth+1)'))
                if width==1730:
                    bounds=js('Object.fromEntries([".sidebar",".chat-panel",".events-panel",".chat-main","#chat-input"].map(s=>{const r=document.querySelector(s).getBoundingClientRect();return[s,{x:r.x,y:r.y,width:r.width,height:r.height}]}))')
                    (OUT/'layout.json').write_text(json.dumps(bounds,indent=2),encoding='utf-8')
                    check('reference three-column widths',abs(bounds['.sidebar']['width']-258)<2 and abs(bounds['.chat-panel']['width']-834)<8 and abs(bounds['.events-panel']['width']-444)<8)
                run('screenshot',str(OUT/f'chat-{width}.png'))
            run('set','viewport','1730','909')
            run('click','#chat-file-library')
            check('file library still opens',js('!!document.querySelector("dialog[open] [data-resource-list]")'))
            run('press','Escape')
            run('click','#chat-agent-tools')
            run('wait','--fn','document.querySelector("#chat-tool-dialog").open')
            check('tool permissions dialog still opens',js('document.querySelector("#chat-tool-dialog").open'))
            run('click','#chat-tool-close')
            run('click','[data-f="episodic"]')
            check('event filters update timeline',js('document.querySelector("#event-list").dataset.filter==="episodic"&&document.querySelector("#event-list").style.getPropertyValue("--timeline-count")==="0"'))
            run('click','[data-f="all"]')
            run('click','#event-list li:first-child')
            check('event details still open',js('document.querySelector(".evd-panel").getAttribute("aria-hidden")==="false"'))
            run('press','Escape')
            run('fill','#chat-input','保留未发送草稿')
            run('click','[data-view="help"]')
            check('help uses the same shared sidebar',js('document.body.dataset.view==="help"&&getComputedStyle(document.querySelector(".sidebar")).flexBasis==="258px"'))
            run('click','[data-view="chat"]')
            check('view switching preserves draft',js('document.querySelector("#chat-input").value==="保留未发送草稿"'))
            check('reference styles keep keyboard focus indication',js('!![...document.styleSheets].filter(s=>s.href?.includes("chat-reference.css")).flatMap(s=>[...s.cssRules]).find(r=>r.selectorText?.includes(":focus-visible"))'))
            # Compare shared geometry during the first painted frame as well as
            # after module loading. Mobile navigation scroll is normalized out.
            js('''window.__shellCapture=()=>{
              const rect=e=>{const r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height].map(n=>Math.round(n*100)/100)};
              const nav=document.querySelector('.side-nav');
              return {boxes:Object.fromEntries(['.app-shell','.sidebar','.sidebar .brand','.side-nav','.sidebar-footer','.main-col','.status-float','.app-main'].map(s=>[s,rect(document.querySelector(s))])),
                buttons:[...nav.querySelectorAll('.side-item')].map(e=>{const r=rect(e);r[0]=Math.round((r[0]+nav.scrollLeft)*100)/100;r[1]=Math.round((r[1]+nav.scrollTop)*100)/100;return {id:e.dataset.view,rect:r,font:getComputedStyle(e).font,icon:getComputedStyle(e.querySelector('.nav-ico')).content}})};
            };window.__shellFrames=[];window.__shellObserver=new MutationObserver(()=>{window.__shellFrames.push(window.__shellCapture());requestAnimationFrame(()=>window.__shellFrames.push(window.__shellCapture()))});window.__shellObserver.observe(document.body,{attributes:true,attributeFilter:['data-view']});true''')
            views=js('[...document.querySelectorAll("#view-tabs .side-item")].map(e=>e.dataset.view)')
            navigation=[]
            for width,height in ((1730,909),(1920,1200),(1440,960),(1024,768),(768,1024),(390,844)):
                run('set','viewport',str(width),str(height));run('click','[data-view="chat"]')
                expected=js('window.__shellCapture()')
                for view in views:
                    js('window.__shellFrames=[];true');run('click',f'#view-tabs [data-view="{view}"]')
                    run('wait','--fn',f'(()=>{{const n=document.querySelector("#view-{view} .view-load-status");return !n||n.hidden||n.querySelector("button")?.hidden===false}})()')
                    sample=js('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve({settled:window.__shellCapture(),frames:window.__shellFrames}))))')
                    snapshots=[sample['settled'],*sample['frames']]
                    navigation.append({'width':width,'view':view,'expected':expected,'actual':sample})
                    (OUT/'navigation-layout.json').write_text(json.dumps(navigation,ensure_ascii=False,indent=2),encoding='utf-8')
                    check(f'{width} {view}: shared frame and every navigation item stay fixed',all(s==expected for s in snapshots))
                    check(f'{width} {view}: no page overflow',js('document.documentElement.scrollWidth<=innerWidth+1'))
                    if width in (1730,390):run('screenshot',str(OUT/f'navigation-{view}-{width}.png'))
                run('click','[data-view="chat"]')
                check(f'{width}: switching all modules preserves chat draft',js('document.querySelector("#chat-input").value==="保留未发送草稿"'))
            js('window.__shellObserver.disconnect();true')
            print(json.dumps({'checks':len(checks),'passed':sum(c['passed'] for c in checks),'output':str(OUT)},ensure_ascii=False))
        finally:
            try:run('close')
            finally:
                server.terminate()
                try:server.wait(timeout=10)
                except subprocess.TimeoutExpired:server.kill();server.wait(timeout=10)

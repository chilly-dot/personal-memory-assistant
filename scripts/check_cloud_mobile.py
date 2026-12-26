"""Actual browser/native-protocol integration with synthetic data, no model calls."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/cloud-mobile-ui';OUT.mkdir(parents=True,exist_ok=True)
PREFIX=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','cloud-mobile-'+uuid.uuid4().hex[:8],
        '--executable-path',os.getenv('PM_TEST_CHROME',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe'),'--json']
checks=[]
def run(*args):
    with (OUT/'cli-out.json').open('w',encoding='utf-8') as out,(OUT/'cli-err.txt').open('w',encoding='utf-8') as err:
        subprocess.run([*PREFIX,*args],stdout=out,stderr=err,timeout=60)
    value=json.loads((OUT/'cli-out.json').read_text('utf-8'))
    if not value['success']:raise RuntimeError(value.get('error'))
    return value['data']
def js(code):return run('eval',code).get('result')
def check(name,value):
    checks.append({'name':name,'passed':bool(value)});(OUT/'results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not value:raise AssertionError(name)
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
def api(path,body=None,token=None):
    headers={'Content-Type':'application/json'}
    if token:headers['Authorization']='Bearer '+token
    request=urllib.request.Request(host+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
    with urllib.request.urlopen(request,timeout=30) as response:return json.load(response)

with tempfile.TemporaryDirectory(prefix='cloud-mobile-qa-',dir=ROOT/'build') as folder:
    env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_APP_HOME':folder,'PM_SKILLS_DIR':str(Path(folder)/'skills'),
         'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    with (OUT/'server.log').open('w',encoding='utf-8') as output:
        server=subprocess.Popen([sys.executable,'-m','uvicorn','backend.main:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=output,stderr=output,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/health',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('isolated server unavailable')
                    time.sleep(.1)
            api('/api/auth/register',{'username':'SyntheticCloudPhone','password':'synthetic-password'})
            run('set','viewport','1440','960');navigate(run,host)
            run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll')
            run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');run('click','.daily-reminder-confirm')
            run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")')
            run('click','.side-item[data-view=settings]');run('click','[data-sblock=devices]')
            run('click','[data-device-workspace-invite]')
            run('wait','--fn','document.querySelector("[data-device-code]").textContent.length===32')
            pair=api('/api/mobile/claim',{'code':js('document.querySelector("[data-device-code]").textContent'),'name':'Synthetic Workspace Phone'})
            run('click','[data-device-refresh]');run('wait','.device-row input')
            run('fill','.device-row input',pair['verification']);run('click','.device-row .primary')
            run('wait','--fn','document.querySelector("[data-device-list]").textContent.includes("已授权资料同步")')
            token=pair['token'];check('explicit pairing grants workspace scope','workspace:sync' in api('/api/mobile/status',token=token)['scopes'])
            run('click','[data-mobile-add]');run('fill','.proactive-dialog input[name=title]','合成晚间健身')
            run('click','.proactive-dialog [type=submit]');run('wait','--fn','!document.querySelector(".proactive-dialog")')
            plans=api('/api/mobile/workspace/records?kind=reminder',token=token)
            check('PC-created reminder is available to native phone',len(plans['items'])==1 and plans['items'][0]['record']['title']=='合成晚间健身')
            op={'operation_id':uuid.uuid4().hex,'item_id':uuid.uuid4().hex,'kind':'memory','values':{'title':'合成手机记录','text':'合成移动端离线实验记录'}}
            first=api('/api/mobile/workspace/operations',op,token)
            check('native retry returns identical durable receipt',api('/api/mobile/workspace/operations',op,token)==first)
            check('phone memory is present in PC account',js('fetch("/api/memory/entries").then(r=>r.json()).then(d=>JSON.stringify(d).includes("合成移动端离线实验记录"))'))
            run('click','.side-item[data-view=library]')
            run('wait','--fn','document.querySelector("#view-library").textContent.includes("合成手机记录")')
            run('wait','--fn','window.pmEventStreamState==="connected"')
            live={'operation_id':uuid.uuid4().hex,'item_id':uuid.uuid4().hex,'kind':'memory','values':{'title':'合成SSE自动刷新','text':'来自手机的第二条实时记录'}}
            api('/api/mobile/workspace/operations',live,token)
            run('wait','--fn','document.querySelector("#view-library").textContent.includes("合成SSE自动刷新")')
            check('native write refreshes the open PC library over SSE',True)
            run('click','.side-item[data-view=settings]');run('click','[data-sblock=devices]')
            note={'operation_id':uuid.uuid4().hex,'item_id':uuid.uuid4().hex,'kind':'notification','values':{'package':'cn.synthetic.notice','title':'合成通知','text':'<img src=x onerror="window.__mobilePwned=1">只作为来源','posted_at':int(time.time()*1000),'source_key':'synthetic-browser-notification'}}
            api('/api/mobile/workspace/operations',note,token)
            run('click','[data-mobile-refresh]');run('wait','--fn','document.querySelector("[data-mobile-notifications]").textContent.includes("只作为来源")')
            check('notification is text rather than executable markup',js('!document.querySelector("[data-mobile-notifications] img")&&!window.__mobilePwned'))
            check('notification does not automatically create a todo',js('fetch("/api/todos").then(r=>r.json()).then(d=>d.length===0)'))
            script=(ROOT/'mobile/android/app/src/main/assets/cloud-downloads.js').read_text('utf-8')
            js(script)
            js('''(()=>{window.__exportMessages=[];const channel=new MessageChannel();channel.port1.onmessage=e=>window.__exportMessages.push(JSON.parse(e.data));window.postMessage('irrelevant-message',location.origin);window.postMessage('pm-download-port',location.origin,[channel.port2]);return true})()''')
            # Detached anchors are used by the real resume/PDF exporters.
            js('''(()=>{const a=document.createElement('a');a.download='合成导出.txt';a.href=URL.createObjectURL(new Blob(['离线导出合成资料'.repeat(12000)],{type:'text/plain'}));a.click();return true})()''')
            run('wait','--fn','window.__exportMessages.some(m=>m.type==="finish")')
            check('detached export preserves chunk order and exact UTF8 bytes',js('''(()=>{const m=window.__exportMessages;const chunks=m.filter(x=>x.type==='chunk');const text=chunks.map(x=>atob(x.data)).join('');return chunks.every((x,i)=>x.sequence===i)&&new TextDecoder().decode(Uint8Array.from(text,c=>c.charCodeAt(0)))==='离线导出合成资料'.repeat(12000)&&text.length===m[0].size})()'''))
            js('''(()=>{window.__exportMessages=[];const f=document.createElement('iframe');f.id='synthetic-resume-frame';document.body.append(f);return true})()''')
            run('wait','--fn','document.getElementById("synthetic-resume-frame").contentWindow.HTMLAnchorElement.prototype.click.name==="patched"')
            js('''(()=>{const w=document.getElementById('synthetic-resume-frame').contentWindow;const a=w.document.createElement('a');a.download='iframe-resume.txt';a.href=w.URL.createObjectURL(new w.Blob(['synthetic-iframe-export'],{type:'text/plain'}));a.click();return true})()''')
            run('wait','--fn','window.__exportMessages.some(m=>m.type==="finish")')
            check('same-origin resume frame export reaches download channel',js('window.__exportMessages.filter(x=>x.type==="chunk").map(x=>atob(x.data)).join("")==="synthetic-iframe-export"'))
            js('document.getElementById("synthetic-resume-frame").remove();window.__pmDownloadCleanup();true')
            for width,height in [(1440,960),(768,1024),(390,844)]:
                run('set','viewport',str(width),str(height));run('screenshot',str(OUT/f'workspace-{width}.png'))
                check(f'{width}px shared workspace does not overflow',js('document.documentElement.scrollWidth<=innerWidth+1'))
                before=js('(()=>{const r=document.querySelector(".settings-layout").getBoundingClientRect();return [r.width,r.height]})()')
                run('click','[data-sblock=diagnostics]')
                after=js('(()=>{const r=document.querySelector(".settings-layout").getBoundingClientRect();return [r.width,r.height]})()')
                check(f'{width}px switching keeps outer layout dimensions',all(abs(a-b)<2 for a,b in zip(before,after)))
                run('click','[data-sblock=devices]')
            print(json.dumps({'checks':len(checks),'passed':sum(c['passed'] for c in checks),'paid_model_calls':False,'android_device_tested':False}))
        except Exception:
            try:run('screenshot',str(OUT/'failure.png'))
            except Exception:pass
            raise
        finally:
            try:run('close')
            finally:
                server.terminate()
                try:server.wait(timeout=10)
                except subprocess.TimeoutExpired:server.kill();server.wait(timeout=10)

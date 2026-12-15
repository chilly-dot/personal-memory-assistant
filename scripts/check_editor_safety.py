"""Real two-tab editor / draft / trash QA with synthetic data only."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/editor-safety';OUT.mkdir(parents=True,exist_ok=True)
prefix=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','editor-'+uuid.uuid4().hex[:8],'--executable-path',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe','--json']
checks=[]
def run(*args):
    with (OUT/'cli-out.json').open('w',encoding='utf-8') as out,(OUT/'cli-err.txt').open('w',encoding='utf-8') as err:subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=60)
    d=json.loads((OUT/'cli-out.json').read_text('utf-8'))
    if not d['success']:raise RuntimeError(d.get('error'))
    return d['data']
def js(code):return run('eval',code).get('result')
def api(path,method='GET',body=None):
    options={'method':method}
    if body is not None:options.update(headers={'Content-Type':'application/json'},body=json.dumps(body,ensure_ascii=False))
    return js(f'fetch({json.dumps(path)},{json.dumps(options)}).then(async r=>{{const d=await r.json();if(!r.ok)throw Error(JSON.stringify(d));return d;}})')
def check(name,passed):
    checks.append({'name':name,'passed':bool(passed)});(OUT/'results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not passed:raise AssertionError(name)
def view(name):
    run('click',f'.side-item[data-view={name}]');run('wait','--fn',f'document.body.dataset.view==={json.dumps(name)}')
def refresh_todos():js('window.dispatchEvent(new Event("todo-changed"))')
def open_trash(kind):
    if kind=='todo':run('click','#todo-more > summary')
    run('click',f'[data-open-recycle={kind}]');run('wait','.recycle-dialog[open] [data-recycle-list]')
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
host=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory(prefix='editor-qa-',dir=ROOT/'build') as folder:
    env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_APP_HOME':folder,'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    with (OUT/'server.log').open('w',encoding='utf-8') as log:
        server=subprocess.Popen([sys.executable,'-m','uvicorn','backend.main:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/api/auth/session',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('isolated server unavailable')
                    time.sleep(.2)
            urllib.request.urlopen(urllib.request.Request(host+'/api/auth/register',data=b'{"username":"EditorSynthetic","password":"synthetic-password"}',headers={'Content-Type':'application/json'})).close()
            run('set','viewport','1440','960');navigate(run,host)
            run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll');run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');run('click','.daily-reminder-confirm');run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")')
            view('todos');item=api('/api/todos','POST',{'title':'双窗口原始标题','notes':'原始说明'})
            identity=item['id'];refresh_todos();run('wait',f'.todo-card[data-id="{identity}"]')
            js('window.confirm=()=>true;window.qaOriginalFetch=window.fetch;window.fetch=(url,opts)=>String(url).includes("/todos/save-capabilities")?Promise.resolve(new Response(JSON.stringify({manual_create_receipts:1}),{headers:{"Content-Type":"application/json"}})):window.qaOriginalFetch(url,opts)')
            run('click',f'.todo-card[data-id="{identity}"] [data-action=delete]')
            run('wait','--fn','document.body.textContent.includes("当前后台尚未支持回收站")')
            check('legacy backend capability blocks destructive UI deletion',api('/api/todos/item/'+identity)['id']==identity and len(api('/api/recycle-bin')['items'])==0)
            js('window.fetch=window.qaOriginalFetch')
            run('click',f'.todo-card[data-id="{identity}"] [data-action=edit]')
            # This is a real second tab sharing the same account and browser.
            run('tab','new');navigate(run,host);view('todos');run('wait',f'.todo-card[data-id="{identity}"]')
            run('click',f'.todo-card[data-id="{identity}"] [data-action=edit]');run('fill','#todo-notes','B窗口更新的说明');run('click','#todo-save');run('wait','--fn','document.querySelector("#todo-edit-id").value===""')
            run('tab','t1');run('fill','#todo-title','A窗口保留的标题');run('click','#todo-save');run('wait','.editor-conflict:not([hidden])')
            check('real two-tab stale edit preserves local input',js('document.querySelector("#todo-title").value==="A窗口保留的标题"'))
            check('other tab update survives conflict',api('/api/todos/item/'+identity)['notes']=='B窗口更新的说明')
            run('screenshot',str(OUT/'two-tab-conflict.png'))
            run('click','[data-conflict-rebase]')
            check('explicit rebase shows new server notes and local title',js('document.querySelector("#todo-notes").value==="B窗口更新的说明"&&document.querySelector("#todo-title").value==="A窗口保留的标题"'))
            run('click','#todo-save');run('wait','--fn','document.querySelector("#todo-edit-id").value===""')
            merged=api('/api/todos/item/'+identity);check('saving merged editor keeps both changes',merged['title']=='A窗口保留的标题' and merged['notes']=='B窗口更新的说明')
            run('fill','#todo-title','刷新恢复的待办草稿');run('fill','#todo-notes','未提交的长说明\n第二行');run('fill','#todo-time-points','暂未确定的时间，保留输入')
            run('wait','--fn','document.querySelector("#todo-form .editor-draft-bar").textContent.includes("已保存")')
            before=len(api('/api/todos?status=all'));js('window.pmMarkClean?.(document.querySelector("#todo-form"))');navigate(run,host);view('todos')
            run('click','[data-editor-drafts=todo]');run('wait','.recycle-dialog[open] [data-draft-restore]');run('click','.recycle-dialog[open] [data-draft-restore]');run('wait','--fn','!document.querySelector(".recycle-dialog[open]")')
            check('todo draft restores exact long text and invalid unfinished date input',js('document.querySelector("#todo-notes").value==="未提交的长说明\\n第二行"&&document.querySelector("#todo-time-points").value==="暂未确定的时间，保留输入"'))
            check('draft restore never creates a todo',len(api('/api/todos?status=all'))==before)
            # Upload a generated text attachment, then exercise visible trash UI.
            attachment=js('(()=>{const f=new FormData();f.append("file",new Blob(["synthetic attachment"],{type:"text/plain"}),"editor-qa.txt");return fetch("/api/attachments/upload",{method:"POST",body:f}).then(r=>r.json());})()')
            target=api('/api/todos','POST',{'title':'回收与附件验证','attachments':[attachment]});refresh_todos();run('wait',f'.todo-card[data-id="{target["id"]}"]')
            js('window.confirm=()=>true');run('click',f'.todo-card[data-id="{target["id"]}"] [data-action=delete]');run('wait','--fn',f'!document.querySelector(".todo-card[data-id=\\"{target["id"]}\\"]")')
            recycle=next(r for r in api('/api/recycle-bin')['items'] if r['title']=='回收与附件验证')['id']
            check('deleted todo attachment remains downloadable',js(f'fetch("/api/attachments/{attachment["file_id"]}").then(r=>r.status===200)'))
            open_trash('todo');run('wait',f'[data-restore="{recycle}"]');run('click',f'[data-restore="{recycle}"]');run('wait','--fn',f'!document.querySelector("[data-restore=\\"{recycle}\\"]")')
            check('visible recycle action restores original todo id',api('/api/todos/item/'+target['id'])['id']==target['id'])
            run('click','[data-recycle-close]');run('wait',f'.todo-card[data-id="{target["id"]}"]');run('click',f'.todo-card[data-id="{target["id"]}"] [data-action=delete]')
            run('wait','--fn',f'!document.querySelector(".todo-card[data-id=\\"{target["id"]}\\"]")')
            recycle=next(r for r in api('/api/recycle-bin')['items'] if r['title']=='回收与附件验证')['id']
            open_trash('todo');run('wait',f'[data-purge="{recycle}"]');run('click',f'[data-purge="{recycle}"]');run('wait','--fn',f'!document.querySelector("[data-purge=\\"{recycle}\\"]")')
            check('explicit purge removes unreferenced attachment',js(f'fetch("/api/attachments/{attachment["file_id"]}").then(r=>r.status===404)'))
            run('click','[data-recycle-close]');js('window.pmMarkClean?.(document.querySelector("#todo-form"))');view('library')
            run('click','#lib-add');run('wait','#entry-modal:not([hidden])');run('fill','#ef-title','关闭后恢复的记忆草稿');run('fill','#ef-text','合成长文本\n这段文字只用于浏览器测试。')
            run('wait','--fn','document.querySelector("#entry-form .editor-draft-bar").textContent.includes("已保存")');run('click','#entry-close');run('click','#lib-add');run('wait','#entry-modal:not([hidden])')
            run('click','[data-editor-drafts=memory]');run('wait','.recycle-dialog[open] [data-draft-restore]');run('press','Escape')
            run('wait','--fn','!document.querySelector(".recycle-dialog[open]")')
            check('Escape closes draft picker while keeping memory editor open',js('!document.querySelector("#entry-modal").hidden'))
            run('click','[data-editor-drafts=memory]');run('wait','.recycle-dialog[open] [data-draft-restore]');run('click','.recycle-dialog[open] [data-draft-restore]');run('wait','--fn','!document.querySelector(".recycle-dialog[open]")')
            check('memory modal draft survives close and restores text',js('document.querySelector("#ef-title").value==="关闭后恢复的记忆草稿"&&document.querySelector("#ef-text").value.includes("只用于浏览器测试")'))
            check('memory draft restore does not write to library',len(api('/api/memory/entries'))==0)
            run('click','#entry-save');run('wait','--fn','document.querySelector("#entry-modal").hidden')
            memories=api('/api/memory/entries');check('explicit memory save writes one record',len(memories)==1)
            run('wait',f'.mem-card[data-id="{memories[0]["id"]}"]');run('click',f'.mem-card[data-id="{memories[0]["id"]}"]');run('wait','[data-act=delete]')
            run('wait','--fn','document.querySelector("#memory-drawer").getAnimations().every(a=>a.playState!=="running")')
            run('click','[data-act=delete]')
            run('wait','--fn','document.querySelector("#memory-drawer").getAttribute("aria-hidden")==="true"')
            check('memory drawer deletion moves record to bin',len(api('/api/memory/entries'))==0 and len(api('/api/recycle-bin?kind=memory')['items'])==1)
            open_trash('memory');run('wait','.recycle-dialog[open] [data-restore]')
            for width,height in [(1024,600),(390,844)]:
                run('set','viewport',str(width),str(height));run('screenshot',str(OUT/f'recycle-{width}.png'))
                check(f'{width}px recycle dialog fits viewport',js('(()=>{const r=document.querySelector(".recycle-dialog[open]").getBoundingClientRect();return r.left>=0&&r.right<=innerWidth+1&&r.top>=0&&r.bottom<=innerHeight+1&&document.documentElement.scrollWidth<=innerWidth+1;})()'))
            run('click','.recycle-dialog[open] [data-restore]');run('wait','--fn','!document.querySelector(".recycle-dialog[open] [data-restore]")')
            check('memory restored with original content',api('/api/memory/entries')[0]['text'].startswith('合成长文本'))
            run('click','[data-recycle-close]')
            usage=api('/api/diagnostics/ai-usage');check('synthetic UI validation makes no model calls',usage['requests']==0)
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

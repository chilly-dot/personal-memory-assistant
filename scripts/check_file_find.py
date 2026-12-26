"""Chrome upload, rename, lookup and byte-for-byte download with synthetic model decisions."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/file-find-ui';OUT.mkdir(parents=True,exist_ok=True)
PREFIX=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','file-find-'+uuid.uuid4().hex[:8],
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

with tempfile.TemporaryDirectory(prefix='file-find-qa-',dir=ROOT/'build') as folder:
    download_dir=Path(folder)/'downloads'
    download_dir.mkdir()
    PREFIX.extend(['--download-path',str(download_dir)])
    env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_APP_HOME':folder,'PM_SKILLS_DIR':str(Path(folder)/'skills'),
         'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    with (OUT/'server.log').open('w',encoding='utf-8') as output:
        server=subprocess.Popen([sys.executable,'-m','uvicorn','scripts.qa_file_find:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=output,stderr=output,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/health',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('isolated server unavailable')
                    time.sleep(.1)
            api('/api/auth/register',{'username':'SyntheticFileFind','password':'synthetic-password'})
            run('set','viewport','1440','960');navigate(run,host)
            run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll')
            run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');run('click','.daily-reminder-confirm')
            run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")')
            run('snapshot','-i')
            def wait_for(condition):run('wait','--fn',condition)
            def frame():return js('[".sidebar",".main-col"].map(s=>{const r=document.querySelector(s).getBoundingClientRect();return [r.x,r.y,r.width,r.height]})')
            raw=(ROOT/'frontend/assets/library-reference/reading-cat.png').read_bytes()
            original=Path(folder)/'IMG_10001.png';original.write_bytes(raw)
            docs=[]
            for i in range(12):
                doc=Path(folder)/f'document{i}.txt'
                doc.write_text(f'工作日程安排第{i}周\n整理工作记录',encoding='utf8')
                docs.append(str(doc))
            run('upload','#chat-file',str(original),*docs)
            wait_for('document.querySelectorAll("#chat-attachment-list .chat-file-chip").length===13&&!document.querySelector("#chat-file").disabled')
            check('batch of 13 without naming or replacement dialogs',js('!document.querySelector(".file-name-dialog,.file-replace-overlay")'))
            run('fill','#chat-input','保存到记忆库');run('click','#chat-send')
            wait_for('document.querySelector(".chat-message-files")?.textContent.includes("工作日程安排第11周.txt")')
            check('automatic image name and batch count',js('document.querySelectorAll("[data-chat-file]").length===13&&document.querySelector(".chat-message-files").textContent.includes("阅读小猫.png")'))
            doc_button='[data-chat-file]:nth-child(2) [data-chat-rename]'
            run('click',doc_button);run('wait','.file-name-dialog[open]')
            check('extension locked outside input',js('document.querySelector("[data-file-name]").value==="工作日程安排第0周"&&document.querySelector("[data-name-suffix]").textContent===".txt"'))
            run('fill','[data-file-name]','修订日程');run('click','.file-name-dialog [type=submit]')
            wait_for('document.querySelector(".chat-message-files").textContent.includes("修订日程.txt")')
            run('click',doc_button);run('wait','.file-name-dialog[open]');run('click','[data-name-restore]')
            wait_for('document.querySelector(".chat-message-files").textContent.includes("document0.txt")')
            check('manual edit and original name restore',True)
            run('click','#chat-file-library');run('wait','.file-library-row')
            run('click','[data-resource-index]');wait_for('document.querySelector("[data-resource-index-status]").textContent.includes("13 个")')
            run('fill','.file-search-form [name=query]','IMG_10001');run('select','.file-search-form [name=file_type]','image')
            run('click','.file-search-form [type=submit]')
            wait_for('document.querySelectorAll(".file-library-row").length===1&&document.querySelector(".file-result-thumbnail")?.naturalWidth>0')
            check('old name finds only renamed image with match reason',js('document.querySelector("[data-resource-list]").textContent.includes("别名")'))
            for width,height in [(1440,960),(768,1024),(390,844)]:
                run('set','viewport',str(width),str(height))
                wait_for(f'innerWidth==={width}')
                check(f'{width}px no overflow',js('(()=>{const d=document.querySelector(".file-library-dialog");return d.scrollWidth<=d.clientWidth+1&&document.documentElement.scrollWidth<=innerWidth+1})()'))
                before=frame()
                run('screenshot',str(OUT/f'files-{width}.png'))
                run('click','[data-resource-name]');run('wait','.file-name-dialog[open]')
                check(f'{width}px stable frame',before==frame())
                run('click','[data-name-keep]');wait_for('!document.querySelector(".file-name-dialog")')
            run('set','viewport','1440','960')
            run('click','[data-resource-close]')
            run('open',host+'/?file-qa=chat')
            run('wait','#chat-input')
            run('fill','#chat-input','找阅读小猫的照片');run('click','#chat-send')
            run('wait','.chat-log .file-original-link')
            check('only matching photo delivered',js('document.querySelectorAll(".chat-log .file-original-link").length===1&&document.querySelector(".chat-log .file-original-link").textContent.includes("阅读小猫")'))
            run('click','.chat-log .file-original-link')
            downloaded=download_dir/'阅读小猫.png'
            deadline=time.monotonic()+10
            while not downloaded.exists() and time.monotonic()<deadline:time.sleep(.1)
            check('browser download matches original bytes',downloaded.exists() and downloaded.read_bytes()==raw)
            # Task panel polling can complete just after the final SSE reply.
            run('wait','#chat-agent-task .file-result-card a[download]')
            check('matching sidebar card only',js('document.querySelectorAll("#chat-agent-task .file-result-card").length===1&&document.querySelector("#chat-agent-task .file-result-card a").href===document.querySelector(".chat-log .file-original-link").href'))
            run('open',host+'/?file-qa=restore')
            run('wait','.chat-log .file-original-link')
            check('history retains original link',js('document.querySelector(".chat-log .file-original-link").textContent.includes("阅读小猫")'))
            run('screenshot',str(OUT/'reply.png'))
            # Fire two independent clipboard events before the first upload settles.
            # Use only our synthetic project asset, never the system clipboard.
            js("""(async()=>{
              const blob=await (await fetch('/static/assets/library-reference/reading-cat.png')).blob();
              for(let i=0;i<2;i++){
                const dt=new DataTransfer();
                dt.items.add(new File([blob],'image.png',{type:'image/png'}));
                document.querySelector('#chat-input').dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}));
              }
              return true;
            })()""")
            wait_for('document.querySelectorAll("#chat-attachment-list .chat-file-chip").length===2&&!document.querySelector("#chat-attachment-list .upload-progress")')
            check('rapid clipboard paste queues both files before naming',js('!document.querySelector(".file-name-dialog")&&document.querySelector("#chat-attachment-list").textContent.includes("粘贴图片-")'))
            run('fill','#chat-input','保存到记忆库');run('click','#chat-send')
            wait_for('document.querySelector("#chat-log").textContent.includes("阅读小猫_02.png")')
            check('related pasted images receive ordered names',js('document.querySelector("#chat-log").textContent.includes("阅读小猫_01.png")'))
            print(len(checks),'passed')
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

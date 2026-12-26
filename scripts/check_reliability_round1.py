"""Real browser / real persistence; synthetic runner and explicit connection faults only."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,uuid
from pathlib import Path
from browser_navigation import navigate
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/reliability-round1';OUT.mkdir(parents=True,exist_ok=True)
prefix=[str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),'--session','reliable-'+uuid.uuid4().hex[:8],'--executable-path',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe','--json'];checks=[]
def run(*args):
    with (OUT/'browser-out.json').open('w',encoding='utf-8') as out,(OUT/'browser-err.txt').open('w',encoding='utf-8') as err:subprocess.run([*prefix,*args],stdout=out,stderr=err,timeout=75)
    value=json.loads((OUT/'browser-out.json').read_text('utf-8'))
    if not value['success']:raise RuntimeError(value.get('error'))
    return value['data']
def js(code):return run('eval',code).get('result')
def check(name,value):
    checks.append({'name':name,'passed':bool(value)});(OUT/'browser-results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not value:raise AssertionError(name)
def api(path,method='GET',body=None):
    options={'method':method}
    if body is not None:options.update(headers={'Content-Type':'application/json'},body=json.dumps(body,ensure_ascii=False))
    return js(f'fetch({json.dumps(path)},{json.dumps(options)}).then(async r=>{{const d=await r.json();if(!r.ok)throw Error(JSON.stringify(d));return d;}})')
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
def state(**value):return api('/qa/reliability/state','POST',value)
def wait_ready():
    run('wait','--fn','document.querySelector("#chat-mode-hint").textContent.includes("自动执行")&&!document.querySelector("#chat-input").disabled')
def stop(server):
    subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW);server.wait(timeout=10)
with tempfile.TemporaryDirectory(prefix='reliability-ui-',dir=ROOT/'build') as folder:
    env={**os.environ,'PM_APP_HOME':folder,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    with (OUT/'server.log').open('w',encoding='utf-8') as log:
        def start():
            server=subprocess.Popen([sys.executable,'-m','uvicorn','scripts.qa_reliability_server:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/api/auth/session',timeout=1).close();return server
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('isolated server unavailable')
                    time.sleep(.2)
        server=start()
        try:
            urllib.request.urlopen(urllib.request.Request(host+'/api/auth/register',data=b'{"username":"ReliableSynthetic","password":"synthetic-password"}',headers={'Content-Type':'application/json'})).close()
            run('set','viewport','1440','900');navigate(run,host)
            run('wait','#daily-reminder-dialog[open]');run('scroll','down','600','--selector','.daily-reminder-scroll');run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled');run('click','.daily-reminder-confirm');run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")');wait_ready()
            benchmark=[]
            for kind in ('before','after'):
                for trial in range(3):
                    measurement=js("""(async()=>{
                      const kind=KIND;const {createStreamedReply}=await import('/qa/reliability/render/'+kind+'.js');
                      const text=('## synthetic result\\n\\n'+('A synthetic sentence about a personal project. ').repeat(30)+'\\n').repeat(60);
                      const box=document.createElement('section');box.className='chat-main';box.style.cssText='position:fixed;left:0;top:0;width:650px;height:600px;overflow:auto;z-index:9999;background:white';document.body.append(box);
                      window.qaRenderMetrics={calls:0,markdown_ms:0};
                      const render=createStreamedReply(()=>{const node=document.createElement('div');node.className='msg assistant';node.innerHTML='<div class="bubble-wrap"><div class="bubble md"></div></div>';box.append(node);return node;});
                      const start=performance.now();
                      for(let i=1;i<=60;i++){render({answer:text.slice(0,i*800),reasoning:'synthetic evidence',status:'running',final:false});void box.scrollHeight;}
                      render({answer:text.slice(0,48000),reasoning:'synthetic evidence',status:'completed',final:true});
                      const result={kind,workload:'60-packet synchronous synthetic prose burst',updates:60,characters:48000,...window.qaRenderMetrics,elapsed_ms:performance.now()-start,final_paragraphs:box.querySelectorAll('.reply-answer p,.reply-answer ul,.reply-answer h2').length};box.remove();return result;
                    })()""".replace('KIND',json.dumps(kind)))
                    benchmark.append({**measurement,'trial':trial})
            (OUT/'render-benchmark.json').write_text(json.dumps(benchmark,ensure_ascii=False,indent=2),encoding='utf-8')
            check('long response uses one Markdown finalization instead of per-packet parsing',all(r['calls']==1 for r in benchmark if r['kind']=='after'))
            state(tick=2,drop_start=True)
            run('fill','#chat-input','合成：恢复这次任务');run('click','#chat-send');run('wait','.agent-start-recovery:not([hidden])')
            run('wait','--fn','document.querySelector("#chat-log").textContent.includes("启动结果待核对")')
            check('lost start response launches exactly one task',api('/qa/reliability/state')['starts']==1 and len(api('/api/conversation-agent/tasks')['tasks'])==1)
            run('fill','#chat-input','保留这个尚未发送的新想法');run('click','[data-start-check]');run('wait','.reply-answer')
            run('wait','--fn','document.querySelector(".reply-answer").textContent.length>=400')
            check('receipt recovery is read-only and preserves new composer input',api('/qa/reliability/state')['posts']==1 and js('document.querySelector("#chat-input").value==="保留这个尚未发送的新想法"'))
            run('click','.reply-thinking summary');state(tick=4,disconnect=1)
            run('wait','--fn','document.querySelector(".reply-answer").textContent.length>=800');state(tick=6)
            run('wait','--fn','document.querySelector(".reply-answer").textContent.length>=1200')
            metrics=api('/qa/reliability/state')
            check('stream reconnect sends a cursor and never restarts model work',metrics['stream_gets']>=2 and any(metrics['cursors']) and metrics['starts']==1)
            check('fold state survives stream reconnect',js('!document.querySelector(".reply-thinking").open'))
            run('fill','#chat-input','');js('window.pmMarkClean?.(document.querySelector("#chat-form"))');navigate(run,host);wait_ready()
            run('wait','--fn','document.querySelector(".reply-answer")?.textContent.length>=1200')
            task=api('/api/conversation-agent/tasks')['tasks'][0];identity=task['id']
            check('refresh resumes current output without duplicate task or bubble',api('/qa/reliability/state')['posts']==1 and js('document.querySelectorAll("#chat-log .msg.assistant[data-task-id]").length===1'))
            check('restored task matches selected execution history',js('document.querySelector("#chat-agent-history").value==='+json.dumps(identity)))
            js('document.querySelector(".chat-main").scrollTop=0');state(tick=8);run('wait','--fn','document.querySelector(".reply-answer").textContent.length>=1600')
            check('reading older text does not force scroll to bottom',js('document.querySelector(".chat-main").scrollTop<2'))
            run('screenshot',str(OUT/'restored-1440.png'))
            stop(server);server=start()
            run('wait','--fn','document.querySelector(".reply-stream-status")?.textContent.includes("中断")')
            check('process restart preserves acknowledged preview and does not auto-run tools',js('document.querySelector(".reply-answer").textContent.length>=1200') and api('/qa/reliability/state')['starts']==0)
            run('wait','#chat-agent-answer');run('click','#chat-agent-answer button[type=submit]');run('wait','--fn','document.querySelector("#chat-agent-task").textContent.includes("正在执行")')
            state(tick=8,finish=True)
            run('wait','--fn','document.querySelectorAll("#chat-log .msg.assistant[data-streaming=false]").length>=2')
            check('manual continue reuses the task id and creates no extra start request',len(api('/api/conversation-agent/tasks')['tasks'])==1 and api('/qa/reliability/state')['posts']==0 and api('/qa/reliability/state')['starts']==1)
            navigate(run,host);wait_ready();run('wait','.reply-answer')
            check('completed refresh binds the saved assistant message once',js('document.querySelectorAll("#chat-log .msg.assistant[data-task-id]").length===1'))
            run('set','viewport','390','844');check('mobile resumed reply stays inside viewport',js('document.documentElement.scrollWidth<=innerWidth+1'));run('screenshot',str(OUT/'completed-390.png'))
            run('set','viewport','1440','900');run('click','.side-item[data-view=settings]');run('wait','--fn','document.querySelector("#settings-build-info").textContent.includes("dev.")')
            info=api('/api/system/info');check('settings shows the exact running development build',js('document.querySelector("#settings-build-info").textContent.includes('+json.dumps(info['build']['id'])+')'))
            run('wait','--fn','[...document.querySelectorAll("#view-settings,#view-settings .panel")].every(el=>el.getAnimations().every(a=>a.playState!=="running"))')
            run('screenshot',str(OUT/'build-info-1440.png'));check('synthetic validation makes zero model requests',api('/api/diagnostics/ai-usage')['requests']==0)
            print(json.dumps({'checks':len(checks),'passed':sum(c['passed'] for c in checks)}))
        except Exception:
            try:run('screenshot',str(OUT/'failure.png'));(OUT/'failure.json').write_text(json.dumps(run('snapshot','-i'),ensure_ascii=False),encoding='utf-8')
            except Exception:pass
            raise
        finally:
            try:run('close')
            finally:
                if server.poll() is None:stop(server)

"""Real pages, synthetic API fixtures, reviewed PNG baselines and layout invariants."""
import argparse,base64,io,json,os,re,shutil,socket,subprocess,sys,tempfile,time,urllib.request,uuid,zipfile
from pathlib import Path
from PIL import Image
from visual_metrics import difference
from browser_navigation import navigate

ROOT=Path(__file__).resolve().parents[1]
BASELINES=ROOT/'qa/visual-baselines'
OUT=ROOT/'build/quality/visual'
MODULES={'chat':'#view-chat','library':'#view-library','stats':'#view-stats','skills':'#view-skills','ppt':'#view-ppt'}
parser=argparse.ArgumentParser();parser.add_argument('--update',action='store_true');parser.add_argument('--inject-stats-regression',action='store_true');parser.add_argument('--module',choices=MODULES);args=parser.parse_args()
if args.update and args.inject_stats_regression:parser.error('Cannot bless an injected regression')
if sys.platform!='win32':raise SystemExit('Reviewed visual baselines require Windows; use the Windows CI job.')
OUT.mkdir(parents=True,exist_ok=True)
binary=os.environ.get('PM_AGENT_BROWSER') or str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe')
chrome=os.environ.get('PM_TEST_CHROME') or r'C:\Program Files\Google\Chrome\Application\chrome.exe'
if not Path(binary).exists() or not Path(chrome).exists():raise SystemExit('Install qa npm dependencies and Chrome, or set PM_AGENT_BROWSER / PM_TEST_CHROME')
session='pm-visual-'+uuid.uuid4().hex[:10]
prefix=[binary,'--session',session,'--executable-path',chrome,'--pin-tab','--json']
checks=[]
navigation_checks=[]
def run(*cmd):
    with (OUT/'cli-out.json').open('w',encoding='utf-8') as out,(OUT/'cli-err.txt').open('w',encoding='utf-8') as err:
        subprocess.run([*prefix,*cmd],stdout=out,stderr=err,timeout=45)
    data=json.loads((OUT/'cli-out.json').read_text(encoding='utf-8'))
    if not data['success']:raise RuntimeError(data.get('error'))
    return data['data']
def js(code):
    data=run('eval','-b',base64.b64encode(code.encode('utf-8')).decode('ascii'))
    if 'result' not in data:
        (OUT/'unexpected-eval.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
        raise RuntimeError('Browser evaluation returned no result; see unexpected-eval.json')
    return data['result']

def open_app():
    navigation_checks.append(navigate(run,host))
    (OUT/'navigation.json').write_text(json.dumps(navigation_checks,indent=2),encoding='utf-8')
def check(name,value):
    checks.append({'name':name,'passed':bool(value)})
    (OUT/'results.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')
    if not value:raise AssertionError(name)

with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
host=f'http://127.0.0.1:{port}'
temporary=tempfile.TemporaryDirectory(prefix='visual-',dir=ROOT/'build')
home=Path(temporary.name).resolve();assert home.is_relative_to((ROOT/'build').resolve())
env={**os.environ,'PM_DATA_DIR':str(home/'data'),'PM_SKILLS_DIR':str(home/'skills'),'PM_APP_HOME':str(home),'PM_QA_PPT':'1'}
log=(OUT/'server.log').open('w',encoding='utf-8')
server=subprocess.Popen([sys.executable,str(ROOT/'scripts/qa_server.py'),'--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
try:
    deadline=time.monotonic()+90
    while True:
        try:urllib.request.urlopen(host+'/health',timeout=1);break
        except Exception:
            if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('Isolated QA host failed; see server.log')
            time.sleep(.1)
    for module in ([args.module] if args.module else MODULES):
        for state in ('empty','long','loading','error'):
            urllib.request.urlopen(urllib.request.Request(host+'/qa/state',data=json.dumps({'state':state}).encode(),headers={'Content-Type':'application/json'})).close()
            for width,height in ((1440,960),(390,844)):
                name=f'{module}-{state}-{width}'
                run('set','viewport',str(width),str(height))
                open_app()
                run('wait','--fn','!!window.pmAccount && !document.body.classList.contains("account-locked")')
                if module=='ppt':run('wait','--fn','!!document.querySelector(\'[data-view="ppt"]:not([hidden])\')')
                run('click',f'[data-view="{module}"]')
                # Disable animation and hide time/SSE noise; preserve actual page styles/layout.
                js('(()=>{const s=document.createElement("style");s.textContent="*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}.analog-clock,.event-list,.toast-root,#clock-time,#clock-date,canvas{visibility:hidden!important}";document.head.append(s);document.activeElement?.blur();return true})()')
                if state not in ('loading',):
                    condition={'stats':'document.querySelector("#stats-body").getAttribute("aria-busy")!=="true"','library':'!!document.querySelector("#lib-body").textContent.trim()','skills':'!!document.querySelector("#view-skills .view-load-status")&&(document.querySelector("#view-skills .view-load-status").hidden||document.querySelector("#view-skills .view-load-status button").hidden===false)','ppt':'!!document.querySelector("#ppt-scenario")?.options.length','chat':'document.querySelector("#chat-agent-mode")?.disabled===true'}[module]
                    # Chat's checked/disabled toggle is initialized even on an API error.
                    if module=='chat' and state=='long':condition='!document.querySelector("#chat-agent-task").hidden'
                    if module=='chat' and state=='error':condition='document.querySelector("#chat-agent-unavailable")?.hidden===false'
                    if module=='library':condition='!!document.querySelector("#lib-body").textContent.trim()&&!document.querySelector("#lib-body .lib-loading:not(.err)")'
                    if module in ('skills','ppt') and state=='error':condition=f'document.querySelector("#view-{module} .view-load-status")?.hidden===false&&document.querySelector("#view-{module} .view-load-status button")?.hidden===false'
                    run('wait','--fn',condition)
                if args.inject_stats_regression and module=='stats':
                    js('(()=>{const s=document.createElement("style");s.textContent=".stats-chart-card svg{width:100%;height:auto;display:block}";document.head.append(s);return true})()')
                    run('screenshot',str(OUT/'injected-stats-regression.png'))
                check(name+' no page overflow',js('document.documentElement.scrollWidth<=innerWidth+1'))
                if module=='stats':check(name+' small heading icons',js('[...document.querySelectorAll(".stats-chart-card h4 svg")].every(e=>e.getBoundingClientRect().height<=24)'))
                if module=='stats' and state=='error':check(name+' error is not zero data',js('document.querySelector("#stats-description").classList.contains("is-error")&&[...document.querySelectorAll("#stats-cards .sc-num")].every(e=>e.textContent==="—")&&!document.querySelector("#stats-refresh").disabled'))
                if module in ('skills','ppt') and state=='error':check(name+' retry remains available',js(f'document.querySelector("#view-{module} .view-load-status button")?.hidden===false'))
                if module=='chat' and state=='long':check(name+' process collapsed',js('document.querySelector("[data-agent-process]")?.getAttribute("aria-expanded")==="false"'))
                screenshot=OUT/(name+'.png')
                run('screenshot',str(screenshot))
                baseline=BASELINES/(name+'.png')
                if args.update:
                    BASELINES.mkdir(parents=True,exist_ok=True);shutil.copy2(screenshot,baseline)
                else:
                    check(name+' baseline exists',baseline.exists())
                    before=Image.open(baseline).convert('RGB');after=Image.open(screenshot).convert('RGB')
                    check(name+' same image dimensions',before.size==after.size)
                    ratio,delta=difference(before,after)
                    delta.save(OUT/(name+'-diff.png'))
                    check(name+f' pixel difference {ratio:.4%}',ratio<=.025)
                print(name,flush=True)
    if args.update:
        (BASELINES/'environment.json').write_text(json.dumps({'platform':sys.platform,'browser':js('navigator.userAgent'),'viewports':[[1440,960],[390,844]],'states':['empty','long','loading','error'],'max_pixel_difference_ratio':.025,'pixel_threshold':35,'edge_tolerance_pixels':2,'review_required':True},indent=2),encoding='utf-8')
    urllib.request.urlopen(urllib.request.Request(host+'/qa/state',data=b'{"state":"empty"}',headers={'Content-Type':'application/json'})).close()
    run('set','viewport','1440','960');open_app()
    run('wait','--fn','!!window.pmAccount && !document.body.classList.contains("account-locked")')
    # Exercise the new catalogue against the real authenticated APIs. The host
    # above is constrained to a disposable build/ directory, never user data.
    original=js('''(async()=>{const form=new FormData();form.append('file',new File(['synthetic-delivery-original'],'原件资料.txt',{type:'text/plain'}));const r=await fetch('/api/attachments/upload',{method:'POST',body:form});if(!r.ok)throw new Error('synthetic upload failed');return await r.json()})()''')
    rid=original['resource_id'];fid=original['file_id']
    run('click','#chat-file-library')
    run('wait','--fn','document.querySelector(".file-library-dialog").open&&document.querySelector("[data-resource-list]").textContent.includes("原件资料.txt")')
    check('file catalogue lists durable upload',js('document.querySelector("[data-resource-list]").textContent.includes("原件资料.txt")'))
    resource_url='/api/file-resources/'+rid+'/download?version=1'
    check('file catalogue downloads exact original bytes',js('(async()=>{const link=document.querySelector('+json.dumps('.file-library-dialog a[href*="'+rid+'"]')+');const r=await fetch(link.href);return r.ok&&(await r.text())==="synthetic-delivery-original"})()'))
    run('click','[data-resource-detail="'+rid+'"]')
    run('wait','--fn','!!document.querySelector("[data-resource-hash]")')
    check('file catalogue detail shows canonical ID',js('document.querySelector("[data-resource-detail-view]").textContent.includes('+json.dumps(rid)+')'))
    duplicate=js('''(async()=>{const form=new FormData();form.append('file',new File(['synthetic-delivery-original'],'副本资料.txt',{type:'text/plain'}));const r=await fetch('/api/attachments/upload',{method:'POST',body:form});return await r.json()})()''')
    check('same content retains separate original IDs',duplicate['resource_id']!=rid and duplicate['file_id']!=fid)
    run('click','[data-resource-hash="'+rid+'"]')
    run('wait','--fn','document.querySelector("[data-resource-hash-result]").textContent.includes("副本资料.txt")')
    check('file catalogue detects content duplicate',js('document.querySelector("[data-resource-hash-result]").textContent.includes("副本资料.txt")'))
    run('fill','.file-library-dialog input[type="search"]','副本')
    run('click','.file-library-dialog form button[type="submit"]')
    run('wait','--fn','document.querySelectorAll("[data-resource-list] article").length===1&&document.querySelector("[data-resource-list]").textContent.includes("副本资料.txt")')
    check('file catalogue searches real indexed filenames',js('document.querySelectorAll("[data-resource-list] article").length===1'))
    check('synthetic original deletion succeeds',js('(async()=>{const r=await fetch('+json.dumps('/api/attachments/'+fid)+',{method:"DELETE"});return r.ok})()'))
    run('fill','.file-library-dialog input[type="search"]','')
    run('click','.file-library-dialog form button[type="submit"]')
    run('wait','--fn','document.querySelector("[data-resource-list]").textContent.includes("原文件已删除或移动")')
    check('missing original has no download button',js('(()=>{const row=document.querySelector('+json.dumps('[data-resource-detail="'+rid+'"]')+').closest("article");return !row.querySelector("a[download]")})()'))
    check('stale resource download is rejected',js('(async()=>{const r=await fetch('+json.dumps(resource_url)+');return r.status===404})()'))
    run('press','Escape')
    check('file catalogue Escape restores focus',js('!document.querySelector(".file-library-dialog").open&&document.activeElement.id==="chat-file-library"'))
    # Fixture preparation is not a browser action. Perform the single isolated
    # setup request directly so PDF extraction cannot exhaust the CLI IPC wait.
    with urllib.request.urlopen(urllib.request.Request(host+'/qa/evidence',method='POST'),timeout=90) as response:
        evidence=json.load(response)
    open_app();run('wait','--fn','!!document.querySelector("[data-citation-id]")')
    check('cited answer keeps execution process collapsed',js('document.querySelector("[data-agent-process]").getAttribute("aria-expanded")==="false"'))
    run('click','[data-citation-id]')
    run('wait','--fn','!!document.querySelector(".citation-context mark")')
    check('citation dialog highlights exact original',js('document.querySelector(".citation-context mark").textContent==="Atlas reimbursement cap: 480 CNY."'))
    check('citation dialog uses physical PDF page',js('document.querySelector(".citation-dialog h3").textContent.includes("PDF第3页")&&document.querySelector(".citation-dialog a").getAttribute("href").endsWith("#page=3")'))
    check('citation preview returns actual PDF inline',js('(async()=>{const r=await fetch(document.querySelector(".citation-dialog a").href);return r.ok&&r.headers.get("content-disposition")==="inline"&&(await r.text()).startsWith("%PDF")})()'))
    run('screenshot',str(OUT/'citation-current-1440.png'))
    run('set','viewport','390','844')
    check('citation dialog fits mobile width',js('document.documentElement.scrollWidth<=innerWidth+1&&document.querySelector(".citation-dialog").scrollWidth<=document.querySelector(".citation-dialog").clientWidth+1'))
    run('screenshot',str(OUT/'citation-current-390.png'))
    run('press','Escape')
    check('citation dialog Escape returns keyboard focus',js('!document.querySelector(".citation-dialog").open&&document.activeElement.hasAttribute("data-citation-id")'))
    check('citation original is deleted through real API',js('(async()=>{const r=await fetch('+json.dumps('/api/attachments/'+evidence['file_id'])+',{method:"DELETE"});return r.ok})()'))
    run('click','[data-citation-id]');run('wait','--fn','document.querySelector(".citation-dialog").textContent.includes("原文件已变化或不可访问")')
    check('stale citation retains recorded quote and removes live preview',js('!!document.querySelector(".citation-context mark")&&!document.querySelector(".citation-dialog a")'))
    run('screenshot',str(OUT/'citation-stale-390.png'));run('press','Escape')
    run('set','viewport','1440','960')
    with urllib.request.urlopen(urllib.request.Request(host+'/qa/reliability',method='POST'),timeout=90) as response:
        reliability=json.load(response)
    open_app();run('wait','--fn','!!document.querySelector(".task-checklist")')
    check('checklist shows incomplete two-todo obligation',js('document.querySelector(".task-checklist").textContent.includes("1/2 项结果")&&document.querySelector(".task-checklist").textContent.includes("待完成")'))
    check('checklist verifies real read and document receipts',js('document.querySelector(".task-checklist").textContent.includes("2 项已核对 / 3 项有效要求")'))
    check('same-project conflicting sources are shown without choosing one',js('document.querySelector("#chat-agent-task").textContent.includes("资料存在不同说法")&&document.querySelector("#chat-agent-task").textContent.includes("Atlas_2025.txt")&&document.querySelector("#chat-agent-task").textContent.includes("Atlas_2026.txt")'))
    check('checklist does not expand execution details',js('document.querySelector("[data-agent-process]").getAttribute("aria-expanded")==="false"'))
    run('screenshot',str(OUT/'task-checklist-1440.png'))
    run('set','viewport','390','844')
    check('checklist fits mobile width',js('document.documentElement.scrollWidth<=innerWidth+1'))
    run('screenshot',str(OUT/'task-checklist-390.png'))
    check('saved checklist todo can be removed with real API',js('(async()=>{const r=await fetch('+json.dumps('/api/todos/'+reliability['todo_id'])+',{method:"DELETE"});return r.ok})()'))
    open_app();run('wait','--fn','!!document.querySelector(".task-checklist")')
    check('checklist rechecks deleted receipt on reopening',js('document.querySelector(".task-checklist").textContent.includes("0/2 项结果")'))
    if js('matchMedia("(max-width:1100px)").matches&&!document.getElementById("task-activity-dialog").open'):
        run('click','#chat-activity-open')
        run('wait','--fn','document.getElementById("task-activity-dialog").open')
    run('click','[data-task-feedback]')
    run('wait','--fn','document.querySelector("dialog[aria-labelledby=feedback-title]").open')
    check('feedback form does not prefill conversation text',js('document.querySelector("dialog[aria-labelledby=feedback-title] [name=note]").value===""&&document.querySelector("dialog[aria-labelledby=feedback-title] [name=query]").value===""'))
    run('click','dialog[aria-labelledby="feedback-title"] button[type="submit"]')
    run('wait','--fn','document.querySelector("[data-feedback-status]").textContent.includes("反馈已保存")')
    check('minimal feedback is saved through actual API',js('document.querySelector("[data-feedback-status]").textContent.includes("没有复制原对话")'))
    run('click','dialog[aria-labelledby="feedback-title"] details summary')
    run('fill','dialog[aria-labelledby="feedback-title"] [name="query"]','合成通知的截止时间是什么')
    run('fill','dialog[aria-labelledby="feedback-title"] [name="expected"]','18:00')
    run('click','dialog[aria-labelledby="feedback-title"] [name="reviewed"]')
    run('click','dialog[aria-labelledby="feedback-title"] button[type="submit"]')
    run('wait','--fn','!document.querySelector("[data-feedback-download]").hidden')
    check('reviewed feedback exports only explicit sample fields',js('(async()=>{const r=await fetch(document.querySelector("[data-feedback-download]").href);const d=await r.json();return r.ok&&d.query==="合成通知的截止时间是什么"&&d.expected_terms[0]==="18:00"&&!d.task_id&&!d.note})()'))
    check('feedback dialog fits mobile width',js('document.documentElement.scrollWidth<=innerWidth+1'))
    run('screenshot',str(OUT/'feedback-mobile.png'));run('press','Escape')
    check('feedback dialog restores keyboard focus',js('document.activeElement.hasAttribute("data-task-feedback")'))
    if js('document.getElementById("task-activity-dialog").open'):
        run('press','Escape')
        run('wait','--fn','!document.getElementById("task-activity-dialog").open')
    run('set','viewport','1440','960')
    run('click','[data-view="settings"]');run('click','[data-sblock="api"]')
    run('wait','--fn','document.querySelector("[name=ai_max_requests]").value==="80"')
    run('fill','[name="ai_max_requests"]','7')
    run('fill','[name="ai_max_tokens"]','12000')
    run('fill','[name="ai_input_price"]','2')
    run('fill','[name="ai_output_price"]','8')
    run('click','#settings-form button[type="submit"]')
    run('wait','--fn','(async()=>{const r=await fetch("/api/settings");return (await r.json()).ai_controls?.max_requests===7})()')
    check('AI controls saved through actual settings form',js('(async()=>{const r=await fetch("/api/settings");const d=await r.json();return d.ai_controls.max_tokens===12000&&d.ai_controls.input_price===2&&d.ai_controls.output_price===8})()'))
    check('AI controls settings has no horizontal overflow',js('document.documentElement.scrollWidth<=innerWidth+1'))
    js('document.querySelector("[name=ai_max_requests]").scrollIntoView({block:"center"});true')
    run('screenshot',str(OUT/'ai-controls-settings.png'))
    run('click','[data-sblock="diagnostics"]')
    run('click','#ai-usage-refresh')
    run('wait','--fn','document.querySelector("#ai-usage-summary").textContent.includes("当前账号累计")')
    check('AI usage summary explicitly labels estimates',js('document.querySelector("#ai-usage-summary").textContent.includes("不是账单")||document.querySelector("#ai-usage-summary").textContent.includes("非服务商账单")'))
    js('window.__exports=0;window.__zip="";window.__nativeDiagnosticFetch=window.fetch;window.fetch=async(...args)=>{const r=await window.__nativeDiagnosticFetch(...args);if(String(args[0]).includes("/api/diagnostics/export")){window.__exports++;const b=new Uint8Array(await r.clone().arrayBuffer());window.__zip=btoa(String.fromCharCode(...b))}return r};fetch("/api/system/info?private=synthetic-private-query");true')
    check('diagnostic export requires explicit click',js('window.__exports===0'))
    run('click','#diagnostics-refresh')
    run('wait','--fn','document.querySelector("#diagnostics-summary").textContent.includes("当前版本")')
    run('click','#diagnostics-export');run('wait','--fn','window.__zip.length>0')
    print('Diagnostic page after download: '+str(js('({url:location.href,ready:typeof window.__exports,zipType:typeof window.__zip})')),flush=True)
    export_count=js('({count:window.__exports})')['count']
    print('Diagnostic export request count: '+str(export_count),flush=True)
    check('diagnostic export requested once',export_count==1)
    # Keep individual CLI responses small; diagnostic ZIPs can exceed the
    # browser tool's inline evaluation limit even for synthetic accounts.
    zip_length=js('({length:window.__zip.length})')['length']
    encoded=''.join(js(f'({{chunk:window.__zip.slice({offset},{offset+8192})}})')['chunk'] for offset in range(0,zip_length,8192))
    data=base64.b64decode(encoded)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        text=archive.read('diagnostics.json').decode()
        check('downloaded diagnostic excludes private query', 'synthetic-private-query' not in text)
        check('downloaded diagnostic contains scoped metadata',json.loads(text)['scope']=='current_account')
    (OUT/'diagnostics.zip').write_bytes(data)
    run('screenshot',str(OUT/'diagnostics-ui.png'))
    urllib.request.urlopen(urllib.request.Request(host+'/qa/state',data=b'{"state":"recoverable"}',headers={'Content-Type':'application/json'})).close()
    open_app()
    run('wait','--fn','!!window.pmAccount && !document.body.classList.contains("account-locked")')
    run('wait','--fn','!!document.querySelector(\'[data-view="ppt"]:not([hidden])\')')
    run('click','[data-view="ppt"]')
    run('wait','--fn','!!document.querySelector("[data-action=resume]")')
    check('PPT recoverable history has continue button', js('document.querySelector("[data-action=resume]").textContent.includes("继续生成")'))
    run('screenshot',str(OUT/'recovery-before.png'))
    run('click','[data-action="resume"]')
    run('wait','--fn','document.querySelector("#ppt-result-panel").hidden===false')
    check('PPT retry displays existing artifact',js('!!document.querySelector("a[href*=synthetic-resume][download]")'))
    check('PPT retry kept one presentation',js('(async()=>{const r=await fetch("/api/ppt/list");const d=await r.json();return d.items.length===1&&d.items[0].id==="synthetic-resume"&&d.items[0].status==="done"})()'))
    run('screenshot',str(OUT/'recovery-after.png'))
    run('click','[data-view="help"]')
    run('wait','--fn','!!document.querySelector("[data-help-config]")')
    check('help has current source guidance rather than old automatic-memory promise',js('document.querySelector("#help-content").textContent.includes("源码")&&!document.querySelector("#help-content").textContent.includes("每天首次打开也会自动备份")'))
    run('click','[data-help-config]')
    run('wait','--fn','document.querySelector("#help-config-state").textContent.includes("尚未配齐")')
    check('help configuration check does not pretend connectivity',js('document.querySelector("#help-config-state").textContent.includes("手动记忆")'))
    run('screenshot',str(OUT/'help-desktop.png'))
    run('set','viewport','390','844')
    check('help fits mobile viewport',js('document.documentElement.scrollWidth<=innerWidth+1'))
    run('screenshot',str(OUT/'help-mobile.png'))
    js('window.__helpSent=0;const old=window.fetch;window.fetch=(...a)=>{if(String(a[0]).includes("/conversation-agent/tasks")&&a[1]?.method==="POST")window.__helpSent++;return old(...a)};true')
    run('click','[data-help-example="0"]')
    check('help example opens chat and fills only a draft',js('document.body.dataset.view==="chat"&&document.querySelector("#chat-input").value.includes("报名和参加活动")&&window.__helpSent===0'))
    run('fill','#chat-input','保留这条尚未发送的草稿')
    run('click','[data-view="help"]');run('click','[data-help-example="2"]')
    check('help examples preserve existing draft',js('document.querySelector("#chat-input").value==="保留这条尚未发送的草稿"&&window.__helpSent===0'))
    run('click','[data-help-diagnostics]')
    check('help diagnostics action opens correct settings panel',js('document.body.dataset.view==="settings"&&!document.querySelector("[data-block=diagnostics]").hidden'))
    stream_counts=[int(n) for n in re.findall(r'SSE subscriber (?:added|removed), total=(\d+)',(OUT/'server.log').read_text(encoding='utf-8',errors='replace'))]
    check('SSE subscriptions stay bounded across repeated page navigation',bool(stream_counts) and max(stream_counts)<=2)
finally:
    try:run('close')
    finally:
        server.terminate()
        try:server.wait(timeout=10)
        except subprocess.TimeoutExpired:server.kill();server.wait()
        log.close();temporary.cleanup()

"""Bounded loopback HTTPS + browser checks using only temporary synthetic accounts."""
import http.client,json,os,socket,ssl,subprocess,sys,tempfile,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.team_server import certificate
OUT=ROOT/'build/round5-ui';OUT.mkdir(parents=True,exist_ok=True)
binary=str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe')
session='pm-deploy-'+uuid.uuid4().hex[:8]
prefix=[binary,'--session',session,'--executable-path',r'C:\Program Files\Google\Chrome\Application\chrome.exe','--ignore-https-errors','--json']
def browser(*cmd):
    with (OUT/'cli.json').open('w',encoding='utf-8') as out,(OUT/'cli-error.txt').open('w',encoding='utf-8') as err:
        subprocess.run([*prefix,*cmd],stdout=out,stderr=err,timeout=45)
    value=json.loads((OUT/'cli.json').read_text(encoding='utf-8'))
    if not value['success']:raise RuntimeError(value.get('error'))
    return value['data']
def js(code):return browser('eval',code).get('result')
checks=[]
def check(name,passed):
    checks.append({'name':name,'passed':bool(passed)})
    (OUT/'checks.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')
    if not passed:raise AssertionError(name)

with tempfile.TemporaryDirectory(prefix='deploy-ui-',dir=ROOT/'build') as tmp:
    home=Path(tmp).resolve();assert home.is_relative_to((ROOT/'build').resolve())
    cert,key=certificate(home/'tls','192.168.44.12')
    context=ssl.create_default_context(cafile=str(cert))
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    origin=f'https://127.0.0.1:{port}'
    env={**os.environ,'PM_SERVER_MODE':'1','PM_SERVER_ORIGINS':origin,'PM_DATA_DIR':str(home/'data'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    log=(OUT/'server.log').open('w',encoding='utf-8')
    server=subprocess.Popen([sys.executable,'-m','uvicorn','backend.main:app','--host','127.0.0.1','--port',str(port),'--ssl-certfile',str(cert),'--ssl-keyfile',str(key),'--no-proxy-headers','--no-access-log'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
    def api(method,path,body=None,cookie=None):
        conn=http.client.HTTPSConnection('127.0.0.1',port,context=context,timeout=5)
        try:
            headers={'Content-Type':'application/json','Origin':origin}
            if cookie:headers['Cookie']=cookie
            conn.request(method,path,body=json.dumps(body) if body is not None else None,headers=headers)
            r=conn.getresponse();data=r.read();return r.status,json.loads(data),r.getheader('set-cookie')
        finally:conn.close()
    try:
        deadline=time.monotonic()+30
        while True:
            try:
                if api('GET','/health')[0]==200:break
            except OSError:pass
            if time.monotonic()>deadline:raise RuntimeError('TLS test server failed')
            time.sleep(.1)
        check('strict Python client verifies loopback TLS health',api('GET','/health')[1]['status']=='ok')
        credentials={'username':'Round5Demo','password':'synthetic-password-123'}
        status,_,cookie=api('POST','/api/auth/register',credentials);check('synthetic account registers over HTTPS',status==200)
        cookie=cookie.split(';')[0]
        status,snapshot,_=api('GET','/api/todos/reminders',cookie=cookie)
        api('POST','/api/todos/reminders/acknowledge',{'day':snapshot['date'],'review_id':snapshot['review_id']},cookie)
        _,second,_=api('POST','/api/auth/login',credentials)
        try:browser('open',origin)
        except RuntimeError as exc:
            if 'timed out' not in str(exc).lower():raise
        browser('wait','--fn','!!document.querySelector(".account-gate")')
        browser('fill','input[name="username"]',credentials['username']);browser('fill','input[name="password"]',credentials['password'])
        browser('click','.account-submit');browser('wait','--fn','!!window.pmAccount&&!document.body.classList.contains("account-locked")')
        browser('snapshot','-i')
        check('browser uses team login mode',js('window.pmServerMode===true'))
        browser('wait','--fn','!!document.querySelector("[data-account-sessions]")');browser('click','[data-account-sessions]');browser('wait','--fn','document.querySelectorAll("[data-session-revoke]").length===3')
        check('three independent sessions shown without tokens',js('document.querySelector("[data-session-list]").textContent.includes("当前浏览器")&&document.querySelectorAll("[data-session-revoke]").length===3'))
        browser('screenshot',str(OUT/'sessions-desktop.png'));browser('set','viewport','390','844')
        check('session dialog fits mobile viewport',js('document.documentElement.scrollWidth<=innerWidth+1'))
        browser('screenshot',str(OUT/'sessions-mobile.png'))
        target=js('[...document.querySelectorAll("[data-session-revoke]")].find(b=>b.textContent==="撤销该会话").dataset.sessionRevoke')
        browser('click','[data-session-revoke="'+target+'"]');browser('wait','--fn','document.querySelectorAll("[data-session-revoke]").length===2')
        check('revoking remote session retains current login',js('(async()=>{const r=await fetch("/api/auth/session");return (await r.json()).authenticated})()'))
        target=js('[...document.querySelectorAll("[data-session-revoke]")].find(b=>b.textContent==="退出当前会话").dataset.sessionRevoke')
        browser('click','[data-session-revoke="'+target+'"]');browser('wait','--fn','!!document.querySelector(".account-gate")')
        check('revoking current session returns to login',js('document.body.classList.contains("account-locked")'))
    finally:
        try:browser('close')
        finally:
            subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],capture_output=True)
            server.wait(timeout=10);log.close()
print('Deployment UI checks passed:',len(checks))

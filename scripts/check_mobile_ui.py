"""Real browser + real API; synthetic accounts and ephemeral server only."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from browser_navigation import navigate

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'build/mobile-ui'; OUT.mkdir(parents=True,exist_ok=True)
PREFIX = [str(ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'), '--session', 'mobile-'+uuid.uuid4().hex[:8],
          '--executable-path', os.environ.get('PM_TEST_CHROME',r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe'), '--json']
checks=[]


def run(*args):
    # Windows daemon startup can inherit pipes; regular files avoid waiting for
    # a detached browser daemon to close the original stdout handle.
    with (OUT/'cli-out.json').open('w',encoding='utf-8') as out, (OUT/'cli-err.txt').open('w',encoding='utf-8') as err:
        subprocess.run([*PREFIX,*args],stdout=out,stderr=err,timeout=60)
    data=json.loads((OUT/'cli-out.json').read_text('utf-8'))
    if not data['success']: raise RuntimeError(data.get('error'))
    return data['data']


def js(code): return run('eval',code).get('result')
def check(name,passed):
    checks.append({'name':name,'passed':bool(passed)})
    (OUT/'results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    if not passed:raise AssertionError(name)


with socket.socket() as s: s.bind(('127.0.0.1',0));port=s.getsockname()[1]
host=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory(prefix='mobile-ui-',dir=ROOT/'build') as folder:
    env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_APP_HOME':folder,'PM_SKILLS_DIR':str(Path(folder)/'skills'),
         'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    with (OUT/'server.log').open('w',encoding='utf-8') as log:
        server=subprocess.Popen([sys.executable,'-m','uvicorn','backend.main:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline=time.monotonic()+90
            while True:
                try:urllib.request.urlopen(host+'/api/auth/session',timeout=1).close();break
                except Exception:
                    if time.monotonic()>deadline or server.poll() is not None:raise RuntimeError('isolated server unavailable')
                    time.sleep(.2)
            # Seed only the synthetic account via the real auth API. Device
            # workflows below use the visible UI, not a scripted API substitute.
            registration=urllib.request.Request(host+'/api/auth/register',data=b'{"username":"SyntheticDeviceUser","password":"synthetic-password"}',headers={'Content-Type':'application/json'})
            urllib.request.urlopen(registration).close()
            run('set','viewport','1440','960')
            navigate(run,host)
            run('wait','#daily-reminder-dialog[open]')
            run('scroll','down','600','--selector','.daily-reminder-scroll')
            run('wait','--fn','!document.querySelector(".daily-reminder-confirm").disabled')
            run('click','.daily-reminder-confirm')
            run('wait','--fn','!document.querySelector("#daily-reminder-dialog[open]")')
            run('click','.side-item[data-view=settings]')
            run('wait','[data-sblock=devices]');run('click','[data-sblock=devices]')
            run('wait','--fn','document.querySelector("[data-device-list]").textContent.includes("还没有")')
            check('new account device list is empty',js('document.querySelector("[data-device-list]").textContent.includes("还没有")'))
            run('click','[data-device-invite]')
            run('wait','--fn','document.querySelector("[data-device-code]").textContent.length===32')
            code=js('document.querySelector("[data-device-code]").textContent')
            request=urllib.request.Request(host+'/api/mobile/claim',data=json.dumps({'code':code,'name':'<script>Synthetic Android</script>'}).encode(),headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request) as response: pair=json.load(response)
            run('click','[data-device-refresh]');run('wait','--fn','!!document.querySelector(".device-row input")')
            check('device name is rendered as text',js('document.querySelector(".device-row strong").textContent.includes("<script>")&&!document.querySelector(".device-row script")'))
            run('fill','.device-row input',pair['verification']);run('click','.device-row .primary')
            run('wait','--fn','document.querySelector("[data-device-list]").textContent.includes("已授权")')
            check('desktop approval authorizes native token',json.load(urllib.request.urlopen(urllib.request.Request(host+'/api/mobile/status',headers={'Authorization':'Bearer '+pair['token']})))['state']=='approved')
            for width,height in [(1440,960),(1024,768),(768,1024),(390,844)]:
                run('set','viewport',str(width),str(height))
                run('screenshot',str(OUT/f'devices-{width}.png'))
                check(f'{width}px no horizontal overflow',js('document.documentElement.scrollWidth<=innerWidth+1'))
                before=js('(()=>{const r=document.querySelector(".settings-layout").getBoundingClientRect();return {width:r.width,height:r.height}})()')
                run('click','[data-sblock=diagnostics]')
                after=js('(()=>{const r=document.querySelector(".settings-layout").getBoundingClientRect();return {width:r.width,height:r.height}})()')
                check(f'{width}px settings outer dimensions remain stable',abs(before['width']-after['width'])<2 and abs(before['height']-after['height'])<2)
                run('click','[data-sblock=devices]')
            run('click','.device-row button:last-child');run('wait','--fn','document.querySelector("[data-device-list]").textContent.includes("已撤销")')
            try:urllib.request.urlopen(urllib.request.Request(host+'/api/mobile/status',headers={'Authorization':'Bearer '+pair['token']}));revoked=False
            except urllib.error.HTTPError as error:revoked=error.code==401
            check('revoke button immediately invalidates token',revoked)
            check('pairing code not persisted in browser storage',js(f'!JSON.stringify(localStorage).includes({json.dumps(code)})'))
            print(json.dumps({'checks':len(checks),'passed':sum(row['passed'] for row in checks)}))
        except Exception:
            try:
                (OUT/'failure-snapshot.json').write_text(json.dumps(run('snapshot','-i'),ensure_ascii=False),encoding='utf-8')
                run('screenshot',str(OUT/'failure.png'))
            except Exception:pass
            raise
        finally:
            try:run('close')
            finally:
                subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
                try:server.wait(timeout=10)
                except subprocess.TimeoutExpired:server.kill();server.wait(timeout=10)

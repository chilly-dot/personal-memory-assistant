"""Real HTTPS + independent browser sessions, synthetic data, zero paid model calls."""
import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid

import httpx

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build'/'quality'/'teams'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--lan-ip', required=True)
    parser.add_argument('--openssl', default=shutil.which('openssl'))
    args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    binary=ROOT/'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'
    chrome=r'C:\Program Files\Google\Chrome\Application\chrome.exe'
    checks=[]
    def check(name, passed):
        checks.append({'name':name,'passed':bool(passed)})
        (OUT/'results.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
        if not passed: raise AssertionError(name)
    with socket.socket() as sock:
        sock.bind((args.lan_ip,0)); port=sock.getsockname()[1]
    url=f'https://{args.lan_ip}:{port}'
    home=tempfile.TemporaryDirectory(prefix='teams-qa-',dir=ROOT/'build')
    folder=Path(home.name)
    sessions=['pm-team-'+uuid.uuid4().hex[:9] for _ in range(2)]
    serverlog=(OUT/'server.log').open('w',encoding='utf-8')
    env={**os.environ,'PM_APP_HOME':str(folder),'PM_SKILLS_DIR':str(folder/'unused-skills'), 'PYTHONIOENCODING':'utf-8'}
    server=subprocess.Popen([sys.executable,'-m','backend.team_server','--lan-ip',args.lan_ip,
        '--port',str(port),'--data-dir',str(folder/'data'),'--openssl',str(args.openssl)],cwd=ROOT,env=env,
        stdout=serverlog,stderr=serverlog,creationflags=subprocess.CREATE_NO_WINDOW)
    def browser(session,*cmd):
        stdout, stderr=OUT/(session+'-out.json'), OUT/(session+'-err.txt')
        # Persistent browser daemons can retain inherited pipe handles on Windows.
        # Files let the short CLI process finish independently of its daemon.
        with stdout.open('w',encoding='utf-8') as out, stderr.open('w',encoding='utf-8') as err:
            subprocess.run([str(binary),'--session',session,'--executable-path',chrome,
                '--ignore-https-errors','--json',*cmd],stdout=out,stderr=err,timeout=50)
        try: value=json.loads(stdout.read_text('utf-8'))
        except ValueError: raise RuntimeError(stderr.read_text('utf-8')[:500])
        if not value.get('success'): raise RuntimeError(value.get('error'))
        return value['data']
    def js(session,code):
        return browser(session,'eval','-b',base64.b64encode(code.encode()).decode()).get('result')
    def wait(session,condition):
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            if js(session,condition):return
            time.sleep(.2)
        raise AssertionError('Browser condition timed out: '+condition)
    def api_js(session,path,method='GET',body=None):
        options={'method':method}
        if body is not None:options.update(headers={'Content-Type':'application/json'},body=json.dumps(body,ensure_ascii=False))
        return js(session,f"(async()=>{{const r=await fetch({json.dumps(path)},{json.dumps(options)});return {{status:r.status,data:await r.json()}};}})()")
    try:
        with httpx.Client(verify=False,trust_env=False,timeout=5) as http:
            deadline=time.monotonic()+35
            while True:
                try:
                    if http.get(url+'/health').status_code==200:break
                except httpx.HTTPError:pass
                if server.poll() is not None or time.monotonic()>deadline:raise RuntimeError('HTTPS QA service failed; inspect server.log')
                time.sleep(.2)
            check('HTTPS service reachable through actual LAN address', True)
        for session,name in zip(sessions,('QA Team Owner','QA Team Viewer')):
            browser(session,'set','viewport','1440','960')
            browser(session,'open',url)
            browser(session,'snapshot','-i')
            browser(session,'fill','input[name=username]',name)
            browser(session,'fill','input[name=password]','synthetic-only-pass-2026')
            browser(session,'click','.account-mode')
            browser(session,'click','.account-submit')
            wait(session,"Boolean(window.pmAccount && typeof window.switchView==='function')")
            # Daily reminder requires manual acknowledgement in normal operation;
            # acknowledge this synthetic empty-day dialog as a QA user.
            wait(session,"Boolean(document.querySelector('.daily-reminder-confirm:not(:disabled)'))")
            browser(session,'click','.daily-reminder-confirm')
            wait(session,"!document.querySelector('#daily-reminder-dialog')")
            browser(session,'click','button[data-view=teams]')
            wait(session,"!document.getElementById('view-teams').hidden")
        owner,viewer=sessions
        check('Two independently registered browsers stay logged in',all(js(s,"Boolean(window.pmAccount)") for s in sessions))
        browser(owner,'click','#team-create')
        browser(owner,'fill','dialog[open] input[name=name]','雷达成像联合研究组')
        browser(owner,'click','dialog[open] button[type=submit]')
        wait(owner,"Boolean(document.querySelector('#team-space option')) && !document.querySelector('#team-workspace').hidden")
        check('Create organization and default shared space through UI',True)
        browser(owner,'fill','#team-document-title','SAR 目标识别实验安排')
        browser(owner,'fill','#team-document-body','实验地点：南京；研究方向：合成孔径雷达；周五提交目标识别对照实验。')
        browser(owner,'click','#team-save')
        wait(owner,"document.getElementById('team-version').textContent.includes('版本 1')")
        check('Publish a shared note through UI',True)
        state=api_js(owner,'/api/teams')['data'];org=state['organizations'][0]['id'];space=state['spaces'][0]['id']
        invitation=api_js(owner,f'/api/teams/organizations/{org}/invites','POST',{'role':'viewer'})['data']['token']
        browser(viewer,'click','#team-join')
        browser(viewer,'fill','dialog[open] input[name=token]',invitation)
        browser(viewer,'click','dialog[open] button[type=submit]')
        wait(viewer,"document.querySelectorAll('#team-documents [data-document]').length===1")
        browser(viewer,'click','#team-documents [data-document]')
        wait(viewer,"document.getElementById('team-document-body').value.includes('南京')")
        check('Second browser joins and reads published material',True)
        check('Viewer editing and member-management controls hidden',js(viewer,"document.getElementById('team-save').hidden && document.getElementById('team-manage').hidden && document.getElementById('team-document-body').readOnly"))
        denied=api_js(viewer,f'/api/teams/spaces/{space}/documents','POST',{'title':'Forged','body':'Denied'})
        check('Viewer cannot bypass read-only UI with forged request',denied['status']==403)
        browser(viewer,'fill','#team-search-query','目标识别')
        browser(viewer,'click','#team-search button')
        wait(viewer,"document.querySelector('#team-list-caption').textContent.includes('找到 1')")
        check('Chinese keyword search finds correct team document',True)
        browser(owner,'click','#team-manage')
        wait(owner,"Boolean(document.querySelector('dialog[open] [data-member]'))")
        check('Management dialog lists member roles',True)
        browser(owner,'screenshot',str(OUT/'members-desktop.png'))
        browser(owner,'click','dialog[open] [data-close]')
        check('Viewer backup and diagnostics controls hidden',js(viewer,"document.getElementById('team-operations').hidden"))
        browser(owner,'click','#team-operations')
        browser(owner,'snapshot','-i')
        browser(owner,'click','dialog[open] [data-diagnostics]')
        wait(owner,"Boolean(document.querySelector('dialog[open] [data-diagnostics-export]'))")
        check('Organization diagnostic panel displays request percentiles',js(owner,"document.querySelector('dialog[open]').textContent.includes('P95') && document.querySelector('dialog[open]').textContent.includes('通过')"))
        browser(owner,'screenshot',str(OUT/'diagnostics-desktop.png'))
        browser(owner,'set','viewport','390','844')
        check('Diagnostic dialog fits mobile width',js(owner,"document.documentElement.scrollWidth <= innerWidth+1 && document.querySelector('dialog[open]').getBoundingClientRect().width<=innerWidth"))
        browser(owner,'screenshot',str(OUT/'diagnostics-mobile.png'))
        browser(owner,'click','dialog[open] [data-close]')
        browser(owner,'set','viewport','1440','960')
        browser(owner,'click','#team-operations')
        browser(owner,'click','dialog[open] [data-backup]')
        # Capture the generated Blob as well as performing the normal download click.
        js(owner,"window.__qaCreateURL=URL.createObjectURL; URL.createObjectURL=function(blob){window.__qaBackupBlob=blob;return window.__qaCreateURL(blob)}")
        browser(owner,'fill','dialog[open] input[name=password]','synthetic-backup-password')
        browser(owner,'fill','dialog[open] input[name=repeat]','synthetic-backup-password')
        browser(owner,'click','dialog[open] button[type=submit]')
        wait(owner,"Boolean(window.__qaBackupBlob) && !document.querySelector('dialog[open]')")
        encoded=js(owner,"(async()=>{const a=new Uint8Array(await window.__qaBackupBlob.arrayBuffer());return btoa(String.fromCharCode(...a))})()")
        archive=folder/'exported-team.zip';archive.write_bytes(base64.b64decode(encoded))
        check('Encrypted backup generated by actual UI download flow',archive.stat().st_size>100)
        browser(owner,'click','#team-restore')
        browser(owner,'snapshot','-i')
        browser(owner,'upload','dialog[open] input[name=file]',str(archive))
        browser(owner,'fill','dialog[open] input[name=password]','wrong-synthetic-password')
        browser(owner,'click','dialog[open] button[type=submit]')
        wait(owner,"document.querySelector('dialog[open] [role=status]').textContent.includes('密码错误')")
        check('Wrong password leaves user on preview form',True)
        browser(owner,'fill','dialog[open] input[name=password]','synthetic-backup-password')
        browser(owner,'click','dialog[open] button[type=submit]')
        wait(owner,"Boolean(document.querySelector('dialog[open] input[name=confirmed]'))")
        check('Restore preview explains no membership restoration',js(owner,"document.querySelector('dialog[open]').textContent.includes('唯一负责人') && document.querySelector('dialog[open]').textContent.includes('原团队保持原样')"))
        browser(owner,'screenshot',str(OUT/'restore-preview-desktop.png'))
        browser(owner,'check','dialog[open] input[name=confirmed]')
        browser(owner,'click','dialog[open] button[type=submit]')
        wait(owner,"!document.querySelector('dialog[open]') && document.querySelectorAll('#team-space option').length===2")
        copied=api_js(owner,'/api/teams')['data']
        restored=[o for o in copied['organizations'] if o['id']!=org][0]['id']
        restored_space=[s for s in copied['spaces'] if s['org']==restored][0]['id']
        check('Restore creates independent team containing retrieved document',len(api_js(owner,f'/api/teams/spaces/{restored_space}/search?q=目标识别')['data']['results'])==1)
        check('Original viewer gains no access to restored team',api_js(viewer,f'/api/teams/spaces/{restored_space}/documents')['status']==404)
        browser(owner,'select','#team-space',space)
        wait(owner,f"document.querySelector('#team-space').value==={json.dumps(space)}")
        browser(viewer,'screenshot',str(OUT/'team-viewer-desktop.png'))
        browser(viewer,'set','viewport','390','844')
        check('Team page has no horizontal overflow on mobile',js(viewer,"document.documentElement.scrollWidth <= innerWidth+1"))
        browser(viewer,'screenshot',str(OUT/'team-viewer-mobile.png'))
        browser(owner,'click','#team-ask')
        check('Team question entry binds selected space',js(owner,f"window.pmTeamSpace==={json.dumps(space)} && document.querySelector('#chat-team-space').value==={json.dumps(space)}"))
        viewer_id=js(viewer,'window.pmAccount.id')
        check('Remove member succeeds',api_js(owner,f'/api/teams/organizations/{org}/members/{viewer_id}','DELETE')['status']==200)
        check('Removed member cannot search shared material',api_js(viewer,f'/api/teams/spaces/{space}/search?q=雷达')['status']==404)
        js(viewer,'window.switchView("teams")')
        wait(viewer,"!document.getElementById('team-no-space').hidden && document.getElementById('team-workspace').hidden")
        check('Revoked space disappears from second browser after refresh',True)
        check('Owner logout leaves second browser session valid',api_js(owner,'/api/auth/logout','POST')['status']==200 and api_js(viewer,'/api/auth/session')['data']['authenticated'])
        (OUT/'summary.json').write_text(json.dumps({'passed':True,'checks':len(checks),'url':url,
            'physical_computers':1,'independent_browser_sessions':2,'paid_model_calls':False,
            'data':'temporary synthetic data removed after run'},ensure_ascii=False,indent=2),encoding='utf-8')
        print(f'{len(checks)} real HTTPS/browser checks passed; two isolated browser sessions; no paid calls',flush=True)
    except BaseException:
        for session in sessions:
            try: browser(session,'screenshot',str(OUT/(session+'-failure.png')))
            except Exception: pass
        raise
    finally:
        for session in sessions:
            try:browser(session,'close')
            except Exception:pass
        server.terminate()
        try:server.wait(timeout=15)
        except subprocess.TimeoutExpired:server.kill();server.wait(timeout=10)
        serverlog.close()
        home.cleanup()


if __name__=='__main__':main()

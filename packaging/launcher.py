"""Windows 安装版入口：本机服务、独立应用窗口与托盘退出。"""
from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import getpass
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.version import VERSION

APP_HOME = Path(os.environ.get("PM_APP_HOME") or
                (Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "PersonalMemory"))
DATA_HOME = Path(os.environ.get("PM_DATA_DIR") or APP_HOME / "data")
PORT_FILE = APP_HOME / "port.json"
MUTEX_NAME = "Global\\PersonalMemorySingleton-" + getpass.getuser().casefold()
INSTALL_MUTEX = "Global\\PersonalMemoryInstaller-" + getpass.getuser().casefold()


def _notify_error(message: str) -> None:
    logging.error(message)
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(0, message, "个人记忆助手", 0x10)
    else:
        print(message, file=sys.stderr)


def run_skill_python(script: Path, logfile: Path, arguments: list[str]) -> int:
    """Run an approved Python Skill in a separate frozen worker without starting the app."""
    import runpy
    import traceback
    if script.suffix.lower() != '.py' or not script.is_file():
        return 1
    with logfile.open('a', encoding='utf-8') as output:
        previous_stdout, previous_stderr = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = output
        sys.argv = [str(script), *arguments]
        sys.path.insert(0, str(script.parent))
        try:
            runpy.run_path(str(script), run_name='__main__')
            return 0
        except SystemExit as exc:
            if exc.code is None:
                return 0
            if isinstance(exc.code, int):
                return exc.code
            print(exc.code, file=output)
            return 1
        except BaseException:
            traceback.print_exc(file=output)
            return 1
        finally:
            sys.stdout, sys.stderr = previous_stdout, previous_stderr


def _available_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            preferred = int((APP_HOME / 'http-port.txt').read_text())
            if not 1024 <= preferred <= 65535:
                raise ValueError('invalid port')
            sock.bind(('127.0.0.1', preferred))
        except (OSError, ValueError):
            sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as response:
            body = json.load(response)
        return body.get("status") == "ok" and body.get("version") == VERSION
    except (OSError, ValueError, KeyError):
        return False


def _existing_port() -> int | None:
    try:
        port = int(json.loads(PORT_FILE.read_text(encoding="utf-8"))["port"])
        return port if _health(port) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _mutex_present(name):
    if sys.platform != 'win32':
        return False
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenMutexW.argtypes = (ctypes.c_ulong, ctypes.c_bool, ctypes.c_wchar_p)
    kernel.OpenMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = kernel.OpenMutexW(0x100000, False, name)
    if handle:
        kernel.CloseHandle(handle)
        return True
    # Access denied also means another process owns a matching mutex.
    return ctypes.get_last_error() == 5


def _mutex():
    if sys.platform != "win32":
        return None, False
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.ReleaseMutex.argtypes = (ctypes.c_void_p,)
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = kernel.CreateMutexW(None, True, MUTEX_NAME)
    if not handle:
        raise OSError("无法创建程序互斥锁")
    return handle, ctypes.get_last_error() == 183


def _tray_icon(host):
    import pystray
    from PIL import Image

    asset = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "packaging" / "assets" / "app.png"
    icon = Image.open(asset)

    def quit_app(tray, _item):
        threading.Thread(target=host.quit_from_tray, daemon=True).start()

    return pystray.Icon(
        "personal-memory", icon, "个人记忆助手",
        menu=pystray.Menu(
            pystray.MenuItem("打开个人记忆助手", lambda _tray, _item: threading.Thread(target=host.activate, daemon=True).start(), default=True),
            pystray.MenuItem("退出", quit_app),
        ),
    )


def _auto_backup() -> None:
    """每天首次打开自动打包备份（独立线程，失败静默）。"""
    def _run():
        try:
            from backend.api.backup import auto_backup as _ab
            from backend.accounts import remembered, busy
            from backend.runtime_paths import account_scope
            record, _ = remembered()
            if not record:
                return
            with account_scope(record['id']), busy('启动自动备份', record['id']):
                r = _ab()
            if r:
                print(f"[auto-backup] {r['file']} ({r['size']} bytes)")
        except Exception as exc:
            print(f"[auto-backup] skipped: {exc}")
    threading.Thread(target=_run, daemon=True).start()


def _smoke_assistant_features(client) -> None:
    """Exercise the shipped alarms, grounded suggestions and the new avatar asset, without a model."""
    from datetime import datetime,timedelta,timezone
    now=datetime.now(timezone(timedelta(hours=8)))
    due=(now+timedelta(days=2)).replace(hour=18,minute=0).isoformat(timespec='minutes')
    r=client.post('/api/todos',json={'title':'安装验证：考试报名','due_at':due});r.raise_for_status();exam=r.json()
    r=client.post('/api/todos/alarms/poll',json={'audible':False});r.raise_for_status()
    events=[e for e in r.json()['items'] if e['todo_id']==exam['id']]
    if not events:raise RuntimeError('冻结程序未生成关键时间闹钟')
    client.post('/api/todos/alarms/acknowledge',json={'event_ids':[e['id'] for e in events]}).raise_for_status()
    if next(t for t in client.get('/api/todos').json() if t['id']==exam['id'])['status']!='pending':
        raise RuntimeError('确认闹钟错误完成了待办')
    r=client.post('/api/memory/entry',json={'category':'project','title':'安装验证RAG项目','text':'我正在开发个人记忆助手RAG项目，近期计划检查检索准确率。'});r.raise_for_status();memory=r.json()
    before=len(client.get('/api/todos').json())
    r=client.post('/api/suggestions/check');r.raise_for_status();cards=r.json()['items']
    if not cards:raise RuntimeError('冻结程序未提供有依据的建议')
    card=next(c for c in cards if any(s['record_id']==memory['id'] for s in c['evidence']))
    r=client.get('/api/suggestions/'+card['id']+'/evidence');r.raise_for_status()
    if not all(s['current'] for s in r.json()['sources']):raise RuntimeError('安装版建议来源无法核对')
    if len(client.get('/api/todos').json())!=before:raise RuntimeError('建议检查未经同意创建了待办')
    r=client.post('/api/suggestions/'+card['id']+'/accept',json=card['draft']);r.raise_for_status();accepted=r.json()
    repeated=client.post('/api/suggestions/'+card['id']+'/accept',json=card['draft']);repeated.raise_for_status()
    if repeated.json()['created'] or repeated.json()['todo']['id']!=accepted['todo']['id']:raise RuntimeError('安装版建议确认未保持幂等')
    client.delete('/api/todos/'+accepted['todo']['id']).raise_for_status()
    client.delete('/api/todos/'+exam['id']).raise_for_status()
    client.delete('/api/memory/semantic/long/'+memory['id']).raise_for_status()
    client.patch('/api/suggestions/settings',json={'suggestions_enabled':False,'encouragement_enabled':True}).raise_for_status()
    if client.get('/api/suggestions/settings').json()!={'suggestions_enabled':False,'encouragement_enabled':True}:raise RuntimeError('安装版关怀开关失效')
    client.patch('/api/suggestions/settings',json={'suggestions_enabled':True,'encouragement_enabled':True}).raise_for_status()
    for asset in ('app-shell.css','chat-reference.css','todo-alarms.css','proactive.css','components/assistant-animation.js','assets/chat-reference/robot-speaking.gif'):
        client.get('/static/'+asset).raise_for_status()
    gif=client.get('/static/assets/chat-reference/robot-speaking.gif').content
    if gif[:6] not in (b'GIF87a',b'GIF89a'):raise RuntimeError('安装版动画资源不是有效GIF')


def _smoke_diet(client) -> None:
    """Exercise fixed foods, confirmed meals and real weight in the frozen app."""
    from datetime import date
    day = date.today().isoformat()
    r = client.post('/api/diet/foods', json={'name':'安装包合成鸡腿肉', 'basis':'serving', 'kcal':432})
    r.raise_for_status(); food = r.json()
    r = client.post('/api/diet/drafts', json={'day':day, 'meal':'lunch',
        'items':[{'food_id':food['id'], 'amount':1, 'unit':'serving'}], 'client_token':'packaged-diet-smoke'})
    r.raise_for_status(); draft = r.json()
    r = client.post('/api/diet/drafts/'+draft['id']+'/confirm', json={'expected_revision':draft['revision']})
    r.raise_for_status()
    summary = client.get('/api/diet/day', params={'day':day}); summary.raise_for_status()
    assert summary.json()['totals']['kcal'] == 432, 'Packaged meal total mismatch'
    assert summary.json()['totals']['protein_g'] is None, 'Unknown nutrients became zero'
    r = client.put('/api/diet/foods/'+food['id'], json={'name':food['name'], 'basis':'serving',
        'kcal':500, 'expected_revision':food['revision']}); r.raise_for_status()
    assert client.get('/api/diet/day', params={'day':day}).json()['totals']['kcal'] == 432, 'Food edit rewrote recorded meal'
    r = client.put('/api/diet/weight', json={'day':day,'weight_kg':75.0}); r.raise_for_status()
    trend = client.get('/api/diet/trends', params={'end':day,'days':7}); trend.raise_for_status()
    assert trend.json()['points'][-1]['weight_kg'] == 75.0, 'Packaged weight record missing'


def _smoke_memory_workspace(client, identity: str) -> None:
    """Verify recent features in the frozen executable, without a model call."""
    from uuid import uuid4
    from datetime import datetime,timedelta,timezone
    from backend import agent_store as job_agent,conversation_agent
    from backend.runtime_paths import account_scope
    original='安装包原话：周三晚上七点力量训练，膝盖不舒服时改成散步。'
    with account_scope(identity):
        row={'id':uuid4().hex,'kind':'conversation','input':conversation_agent.AgentInput(text=original).model_dump(),
             'created_at':job_agent.stamp(),'updated_at':job_agent.stamp(),'status':'completed','reply':'合成安装包历史回复',
             'sources':{},'events':[],'answers':[],'calls':0,'messages':[{'role':'user','content':original}],
             'observations':[],'files':[],'error':''}
        job_agent.TaskStore().save(row)
    r=client.post('/api/conversation-history/search',json={'query':'膝盖不舒服'});r.raise_for_status()
    hit=next(item for item in r.json()['items'] if item['task_id']==row['id'])
    r=client.post('/api/conversation-history/read',json={'message_id':hit['message_id']});r.raise_for_status()
    if r.json()['text']!=original:raise RuntimeError('冻结程序未完整保留历史原话')
    r=client.post('/api/goals',json={'request_id':uuid4().hex,'goal':{'title':'安装包合成目标'}});r.raise_for_status()
    goal=r.json();client.get('/api/goals/'+goal['id']).raise_for_status()
    r=client.get('/api/routines/templates');r.raise_for_status();template=next(item for item in r.json()['items'] if item['builtin'])
    day=datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    r=client.post('/api/routines/templates/'+template['id']+'/preview',json={'day':day});r.raise_for_status();preview=r.json()
    payload={'day':day,'request_id':uuid4().hex,'preview_token':preview['preview_token'],'expected_revision':template['revision']}
    r=client.post('/api/routines/templates/'+template['id']+'/runs',json=payload);r.raise_for_status();saved=r.json()
    repeated=client.post('/api/routines/templates/'+template['id']+'/runs',json=payload);repeated.raise_for_status()
    if saved['id']!=repeated.json()['id'] or saved['status']!='completed':raise RuntimeError('冻结程序流程保存不幂等')
    for resource in ('conversation-history.css','components/conversation-history.js','components/goals.js','components/routines.js'):
        client.get('/static/'+resource).raise_for_status()


def _smoke_backup(port: int) -> None:
    """Validate the real packaged HTTP service using synthetic isolated accounts."""
    import io
    import httpx
    import pyzipper
    import zipfile
    base = f"http://127.0.0.1:{port}"
    password = 'packaged-backup-smoke'
    categories = ['memory','todos','diet','resumes','presentations','llm_key','embedding','agents']
    with httpx.Client(base_url=base, timeout=60) as client:
        if client.get('/api/todos').status_code != 401:
            raise RuntimeError('未登录数据接口没有被保护')
        r = client.post('/api/auth/register',json={'username':'Packaging QA Alice','password':password})
        r.raise_for_status()
        alice = r.json()['account']['id']
        if client.get('/api/todos').headers.get('cache-control') != 'no-store':
            raise RuntimeError('个人数据响应缺少账号隔离缓存控制')
        client.post('/api/todos',json={'title':'Packaged isolated task'}).raise_for_status()
        _smoke_assistant_features(client)
        plugins = client.get('/api/plugins').json()['plugins']
        if {p["id"] for p in plugins}!={"diet","career","ppt","inbox","ledger","habits","agenda","weekly","filedesk","reviewcards","organizer","atlas","minutes","roadmap","timeline","expiry","journal","priorities","focus","playbooks",'quicknotes','readinglist','decisions'} or any(p['enabled'] for p in plugins):
            raise RuntimeError('核心版首次启动必须没有启用的插件')
        if client.get('/api/diet/foods').status_code!=403:
            raise RuntimeError('未授权的插件接口可访问')
        for plugin in plugins:
            if plugin['id'] in {'diet','ledger','career','ppt'}:
                path = Path(os.environ['PM_SMOKE_PLUGINS'])/(plugin['id']+'.pmplugin')
                with path.open('rb') as stream:
                    client.post('/api/plugins/import',files={'file':(path.name,stream)},timeout=300).raise_for_status()
            else:
                if plugin['source']!='builtin':
                    raise RuntimeError('缺少内置工具 '+plugin['id'])
                client.post('/api/plugins/'+plugin['id']+'/install').raise_for_status()
            client.put('/api/plugins/'+plugin['id'],json=dict(enabled=True,agent=True,permissions=plugin['permissions'])).raise_for_status()
        _smoke_diet(client)
        for path in ('/api/priorities','/static/components/priorities.js','/static/priorities.css',
                     '/api/focus','/static/components/focus.js','/static/focus.css',
                     '/api/quicknotes','/static/components/quicknotes.js','/static/quicknotes.css',
                     '/api/readinglist','/static/components/readinglist.js','/static/readinglist.css',
                     '/api/decisions','/static/components/decisions.js','/static/decisions.css',
                     '/api/playbooks','/static/components/playbooks.js','/static/playbooks.css',
                     '/api/timeline','/api/expiry','/api/journal',
                     '/static/components/timeline.js','/static/components/expiry.js','/static/components/journal.js',
                     '/static/timeline.css','/static/expiry.css','/static/journal.css','/api/atlas','/api/minutes','/api/roadmap','/static/components/atlas.js',
                     '/static/components/minutes.js','/static/components/roadmap.js',
                     '/static/atlas.css','/static/minutes.css','/static/roadmap.css','/api/filedesk','/api/reviewcards','/api/organizer','/static/components/filedesk.js',
                     '/static/components/reviewcards.js','/static/components/organizer.js',
                     '/static/filedesk.css','/static/reviewcards.css','/static/organizer.css','/api/habits','/api/agenda','/api/weekly','/static/components/habits.js',
                     '/static/components/agenda.js','/static/components/weekly.js',
                     '/static/habits.css','/static/agenda.css','/static/weekly.css','/api/inbox','/api/ledger','/static/components/inbox.js','/static/components/ledger.js',
                     '/static/inbox.css','/static/ledger.css','/static/components/plugin-workspace.js'):
            client.get(path).raise_for_status()
        _smoke_memory_workspace(client,alice)
        capabilities = client.get('/api/conversation-agent/capabilities'); capabilities.raise_for_status()
        if capabilities.json().get('version', 0) < 3 or not {'query_ai_news','create_todos'}.issubset(capabilities.json()['tools']):
            raise RuntimeError('安装版缺少新版对话Agent能力')
        capability = client.get('/api/career/capabilities'); capability.raise_for_status()
        if not capability.json().get('workspace'):
            raise RuntimeError('安装版缺少求职工作台')
        skill_directory = Path(capabilities.json()['directory']).resolve()
        if not skill_directory.is_relative_to(APP_HOME.resolve()):
            raise RuntimeError('安装版Skill未使用独立持久目录')
        job = client.post('/api/career/jobs',json={'title':'安装版合成岗位','jd':'负责实验室日常管理、设备登记和学生事务协调。'}); job.raise_for_status()
        job_id = job.json()['id']
        blank = client.post(f'/api/career/jobs/{job_id}/blank-resume',json={}); blank.raise_for_status()
        resume_id = blank.json()['resume_id']
        detail = client.get(f'/api/career/jobs/{job_id}'); detail.raise_for_status()
        if resume_id not in detail.json()['resume_ids']:
            raise RuntimeError('冻结程序无法保存岗位简历关联')
        skill_name = 'packaged-runtime-qa'
        installed = client.put('/api/skills/' + skill_name,json={'instructions':'---\nname: packaged-runtime-qa\ndescription: Synthetic packaging test\n---\nRead local inputs.','enabled':True}); installed.raise_for_status()
        for filename, content in [('scripts/main.py', 'import sys\nfrom pathlib import Path\nprint("packaged-python-worker", sys.argv[1])\nPath("python-result.txt").write_text("ok")\n'),
                                  ('scripts/main.js', 'console.log("packaged-node-worker");require("fs").writeFileSync("node-result.txt","ok");')]:
            saved = client.put('/api/skills/' + skill_name + '/file',json={'path':filename,'content':content}); saved.raise_for_status()
        import asyncio
        from uuid import uuid4
        from backend import conversation_agent as conversation, skills
        from backend.runtime_paths import account_scope
        with account_scope(alice):
            task = {'id':uuid4().hex,'input':conversation.AgentInput(text='Synthetic local script test',skill=skill_name,permission='full').model_dump(),'events':[]}
            task['skill_info'] = skills.snapshot(skill_name, conversation.snapshot_dir(task))
            for filename, marker, artifact in [('scripts/main.py','packaged-python-worker','python-result.txt'),('scripts/main.js','packaged-node-worker','node-result.txt')]:
                result = asyncio.run(conversation.run_script(task,{'path':filename,'args':['worker-argument'],'timeout':20}))
                if result['exit_code'] != 0 or marker not in result['output'] or not (conversation.artifact_dir(task)/'workspace'/artifact).is_file():
                    raise RuntimeError('安装版Skill脚本执行失败：' + filename + ': ' + str(result))
        for path, marker in [('/', 'bk-export-accounts'),('/static/components/accounts.js','initAccountGate'),
                             ('/resume/', '/resume/assets/'),('/static/components/settings.js','showSaveFilePicker'),
                             ('/static/career.css','.career-shell'),('/static/responsive.css','--pm-workspace-width')]:
            resource = client.get(path)
            resource.raise_for_status()
            if marker not in resource.text:
                raise RuntimeError('安装版缺少功能资源：' + path)
        started = client.post('/api/backup/export/jobs',json={'categories':categories,'password':password})
        started.raise_for_status()
        job = started.json()['job_id']
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            status = client.get('/api/backup/export/jobs/' + job).json()
            if status['state'] == 'failed':
                raise RuntimeError(status.get('error','备份失败'))
            if status['state'] == 'ready':
                break
            time.sleep(.1)
        else:
            raise RuntimeError('备份超时')
        if status['percent'] != 100:
            raise RuntimeError('备份进度没有达到100%')
        archive = client.get('/api/backup/export/jobs/' + job + '/download')
        archive.raise_for_status()
        compatible = client.post('/api/backup/export',json={'categories':categories,'password':password,'archive_format':'compatible'})
        compatible.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(compatible.content)) as z:
            if z.testzip() or any(i.flag_bits & 1 for i in z.infolist()):
                raise RuntimeError('通用ZIP外层无法正常读取')
            if 'protected-account.zip' not in z.namelist():
                raise RuntimeError('账号凭据没有随备份保存')
        for data in (archive.content,compatible.content):
            files = {'file':('smoke.zip',data,'application/zip')}
            preview = client.post('/api/backup/preview',files=files,data={'password':password})
            preview.raise_for_status()
            if {c['key'] for c in preview.json()['categories']} != set(categories):
                raise RuntimeError('备份分类遗漏')
            restored = client.post('/api/backup/import',files=files,data={'password':password,'categories':json.dumps(categories)})
            restored.raise_for_status()
        client.post('/api/auth/register',json={'username':'Packaging QA Bob','password':password}).raise_for_status()
        if client.get('/api/todos').json():
            raise RuntimeError('新账号读取到了其他账号的数据')
        if client.get('/api/diet/foods').status_code!=403:
            raise RuntimeError('新账号继承了其他账号的授权')
        with (Path(os.environ['PM_SMOKE_PLUGINS'])/'diet.pmplugin').open('rb') as stream:
            meta=client.post('/api/plugins/import',files={'file':('diet.pmplugin',stream)}).json()
        client.put('/api/plugins/diet',json=dict(enabled=True,permissions=meta['permissions'])).raise_for_status()
        bob_foods = client.get('/api/diet/foods'); bob_foods.raise_for_status()
        # Public reference foods are intentionally shared, custom foods are not.
        if any(not food.get('reference') for food in bob_foods.json()['items']):
            raise RuntimeError('新账号读取到了其他账号的饮食数据')
        bob_day = client.get('/api/diet/day'); bob_day.raise_for_status()
        bob_trends = client.get('/api/diet/trends',params={'days':7}); bob_trends.raise_for_status()
        if bob_day.json()['entries'] or any(point['weight_kg'] is not None for point in bob_trends.json()['points']):
            raise RuntimeError('新账号读取到了其他账号的餐次或体重')
        wrong = client.post('/api/backup/import',files={'file':('smoke.zip',archive.content)},data={'password':password,'categories':'["todos"]'})
        if wrong.status_code != 403:
            raise RuntimeError('不匹配账号被允许恢复备份')
        client.post('/api/auth/login',json={'username':'Packaging QA Alice','password':password}).raise_for_status()
        from datetime import date
        if client.get('/api/diet/day',params={'day':date.today().isoformat()}).json()['totals']['kcal'] != 432:
            raise RuntimeError('安装版饮食备份恢复或账号切换失败')
        if client.get('/api/todos').json()[0]['title'] != 'Packaged isolated task':
            raise RuntimeError('切换账号后原数据丢失')
        # The migration source lives in this smoke test's private temp root.
        from backend.todos import TodoItem
        old_todo = TodoItem(title='Packaged legacy data')
        original = json.dumps([old_todo.model_dump(mode='json')]).encode()
        (DATA_HOME/'todos.json').write_bytes(original)
        legacy = client.post('/api/backup/legacy/preview',json={'source':str(DATA_HOME)})
        legacy.raise_for_status()
        migrated = client.post('/api/backup/legacy/import',json={'source':str(DATA_HOME),
            'source_token':legacy.json()['source_token'],'target_account_id':alice,
            'password':password,'categories':['todos']})
        migrated.raise_for_status()
        if len(client.get('/api/todos').json()) != 2 or (DATA_HOME/'todos.json').read_bytes() != original:
            raise RuntimeError('旧数据迁移失败或修改了源文件')
        client.cookies.clear()
        if not client.get('/api/auth/session').json()['authenticated']:
            raise RuntimeError('默认登录失效')
        client.post('/api/auth/logout').raise_for_status()
        if client.get('/api/auth/session').json()['authenticated']:
            raise RuntimeError('退出后仍自动登录')
    # Toolchain checks run without paid model calls or user data.
    from backend.pptgen.pipeline import detect_tools
    tools = detect_tools()
    if not all(tools.values()):
        raise RuntimeError('缺少PPT预览工具链')
    runtime = Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[1]))
    node = runtime / 'tools' / 'node' / 'node.exe'
    from backend.plugins import package_root
    assets = package_root('ppt') / 'backend' / 'pptgen' / 'assets'
    from backend.external_programs import run_program
    result = run_program([str(node),'-e',"require('pptxgenjs'); console.log('ready')"],cwd=str(assets),capture_output=True,timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode or b'ready' not in result.stdout:
        raise RuntimeError('PPT写入工具不可用')
    import tempfile
    from backend.pptgen.pipeline import _run_node_renderer, _render_previews, _run_qa
    from backend.pptgen.spec import DeckSpec, DeckSlide
    with tempfile.TemporaryDirectory(prefix='pm-packaged-render-') as folder:
        pdir = Path(folder)
        spec = DeckSpec(scenario='literature', qa_profile='group-meeting', title='安装版功能检查',
            slides=[DeckSlide(layout='cover', title='安装版功能检查'),
                    DeckSlide(layout='bullets', title='本地账号隔离', bullets=['账号独立保存', '备份核对后恢复'])])
        _run_node_renderer(spec, pdir)
        montage = _render_previews(pdir, tools)
        if not montage or not montage.is_file() or len(list((pdir/'previews').glob('slide-*.png'))) != 2:
            raise RuntimeError('安装版PPT实际预览渲染失败')
        _run_qa(pdir,'group-meeting')
        if not (pdir/'qa-note.md').exists():
            raise RuntimeError('安装版质检说明未生成')



def run(smoke_result: Path | None = None, autostart: bool = False) -> int:
    APP_HOME.mkdir(parents=True, exist_ok=True)
    DATA_HOME.mkdir(parents=True, exist_ok=True)
    os.environ["PM_DATA_DIR"] = str(DATA_HOME)
    os.environ.setdefault("PM_SKILLS_DIR", str(APP_HOME / ".PsnMory" / "skills"))
    logging.basicConfig(
        filename=str(APP_HOME / "app.log"),
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        encoding="utf-8",
    )

    handle = None
    if smoke_result is None:
        if _mutex_present(INSTALL_MUTEX):
            if not autostart:
                _notify_error('正在安装新版本，请等待安装完成后启动。')
            return 1
        if _mutex_present('Local\\PersonalMemorySingleton'):
            _notify_error('旧版本仍在运行，请先通过旧版托盘菜单退出，再启动新版。')
            return 1
        handle, exists = _mutex()
        if exists:
            if handle:
                ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(ctypes.c_void_p(handle))
            # The first instance publishes IPC only after the service is ready.
            # Wait through cold startup and never create a second window.
            from backend.desktop_host import send_command
            if autostart:
                return 0
            for _ in range(250):
                try:
                    record = json.loads(PORT_FILE.read_text(encoding='utf-8'))
                    result = send_command(record, 'activate', timeout=30)
                    if result.get('ok'):
                        return 0
                    break
                except (OSError, ValueError, KeyError):
                    time.sleep(.1)
            _notify_error("程序正在启动或退出，请稍后重试。")
            return 1

    server = None
    host = None
    thread = None
    try:
        import uvicorn
        from backend.main import app

        port = _available_port()
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=port,
            access_log=False, log_config=None,
        ))
        thread = threading.Thread(target=server.run, name="personal-memory-server", daemon=True)
        thread.start()
        for _ in range(150):
            if server.started and _health(port):
                break
            if not thread.is_alive():
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("本地服务启动超时")
        if not server.started or not _health(port):
            raise RuntimeError("本地服务启动失败，请查看 AppData 中的 app.log")

        if smoke_result is not None:
            _smoke_backup(port)
            smoke_result.parent.mkdir(parents=True, exist_ok=True)
            smoke_result.write_text(json.dumps({"ok": True, "version": app.version,
                                               "port": port, "data_dir": str(DATA_HOME),
                                               "backup_export_verified": True,
                                               "backup_restore_verified": True,
                                               "backup_compatible_zip_verified": True,
                                               "backup_live_progress_verified": True,
                                               "backup_file_choices_verified": True,
                                               "local_accounts_verified": True,
                                               "account_isolation_verified": True,
                                               "legacy_migration_verified": True,
                                               "resume_resources_verified": True,
                                               "ppt_toolchain_verified": True,
                                               "career_workspace_verified": True,
                                               "conversation_capabilities_verified": True,
                                               "key_time_alarms_verified": True,
                                               "grounded_suggestions_verified": True,
                                               "suggestion_confirmation_verified": True,
                                               "animated_avatar_asset_verified": True,
                                                "diet_food_meal_weight_and_backup_verified": True,
                                                "long_conversation_memory_verified": True,
                                                "goals_and_routines_verified": True,
                                               "skill_persistence_verified": True,
                                               "skill_python_node_verified": True}), encoding="utf-8")
            return 0

        from backend.desktop_host import DesktopHost
        host = DesktopHost(port, APP_HOME, _notify_error)
        host.create_window(hidden=autostart)
        record = {'port': port, 'pid': os.getpid(), 'version': VERSION, **host.start_control()}
        temporary = PORT_FILE.with_suffix('.tmp')
        temporary.write_text(json.dumps(record), encoding='utf-8')
        temporary.replace(PORT_FILE)
        (APP_HOME / 'http-port.txt').write_text(str(port), encoding='ascii')
        _auto_backup()
        tray = _tray_icon(host)
        host.run(tray)
        return 0
    except Exception as exc:
        logging.exception("启动失败")
        if smoke_result is not None:
            smoke_result.parent.mkdir(parents=True, exist_ok=True)
            smoke_result.write_text(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), encoding="utf-8")
        else:
            _notify_error(f"启动失败：{exc}")
        return 1
    finally:
        if host is not None:
            host.close()
        if server is not None:
            server.should_exit = True
            if thread is not None:
                thread.join(timeout=15)
        if smoke_result is None:
            PORT_FILE.unlink(missing_ok=True)
        if handle:
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.ReleaseMutex(ctypes.c_void_p(handle))
            kernel.CloseHandle(ctypes.c_void_p(handle))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke-result", type=Path, help="无界面启动并写入健康检查结果")
    parser.add_argument('--autostart', action='store_true', help='登录 Windows 后检查每日待办，确认过则启动到托盘')
    parser.add_argument('--desktop-smoke-result', type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--run-skill-python", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--script-log", type=Path, help=argparse.SUPPRESS)
    args, remaining = parser.parse_known_args()
    if args.run_skill_python:
        if not args.script_log:
            parser.error('Python Skill worker requires --script-log')
        raise SystemExit(run_skill_python(args.run_skill_python, args.script_log, remaining[1:] if remaining[:1] == ['--'] else remaining))
    if args.desktop_smoke_result:
        if not os.environ.get('PM_APP_HOME') or not os.environ.get('PM_DATA_DIR'):
            parser.error('Desktop QA requires an isolated PM_APP_HOME and PM_DATA_DIR')
        from backend.desktop_smoke import run as desktop_smoke
        raise SystemExit(desktop_smoke(APP_HOME, args.desktop_smoke_result))
    if remaining or args.script_log:
        parser.error('Unsupported application arguments')
    raise SystemExit(run(args.smoke_result, args.autostart))

"""Fail closed if private/runtime data were accidentally staged for distribution."""
import hashlib
import json
import re
from pathlib import Path

from verify_icons import VERSION, verify_executable, verify_rounding

root = Path(__file__).resolve().parents[1]
bundle = root / 'dist' / 'PersonalMemory'
private = {'accounts.json', 'local-session.json', 'legacy-claims.json', 'settings.json', 'todos.json', 'vectors.npy', 'agents.sqlite3', 'tasks.sqlite3', 'core.sqlite3', 'todo-alarms.sqlite3', 'ai-usage.sqlite3', 'working-cursors.json', '.env'}
files = [p for p in bundle.rglob('*') if p.is_file()]
bad = [p.relative_to(bundle).as_posix() for p in files
       if p.name in private or p.name.startswith('memories.')
       or any(part in {'profiles','backups','attachments','presentations','promo','.PsnMory'} for part in p.relative_to(bundle).parts)
       or '/backend/data/' in '/' + p.relative_to(bundle).as_posix()]
if bad:
    raise SystemExit('Private data found in bundle: ' + ', '.join(bad))
runtime = bundle / '_internal'
tls = json.loads((root/'build/python-tls.json').read_text(encoding='utf-8-sig'))
for source in tls.values():
    original = Path(source)
    target = runtime/original.name
    if not target.exists() or hashlib.sha256(original.read_bytes()).digest() != hashlib.sha256(target.read_bytes()).digest():
        raise SystemExit('Python TLS DLL was overwritten by a tool dependency')
required = ['frontend/components/accounts.js', 'frontend/components/legacy-migration.js', 'frontend/resume/index.html',
            'frontend/conversation-history.css','frontend/components/conversation-history.js',
            'frontend/components/goals.js','frontend/goals.css','frontend/components/routines.js','frontend/routines.css',
            'frontend/career.css', 'frontend/responsive.css', 'frontend/memory.css', 'frontend/components/career.js',
            'frontend/ppt-reference.css', 'frontend/skill-reference.css', 'frontend/assets/skill-icons.svg', 'frontend/components/ppt.js',
            'frontend/app-shell.css', 'frontend/chat-reference.css', 'frontend/todo-alarms.css', 'frontend/proactive.css',
            'frontend/components/proactive.js', 'frontend/components/todo-alarms.js',
            'frontend/components/assistant-animation.js','frontend/assets/chat-reference/robot-speaking.gif',
            'frontend/components/ppt-presentation.js', 'frontend/assets/ppt-icons.svg',
            'frontend/components/desktop.js', 'webview/lib/WebBrowserInterop.x64.dll',
            'frontend/components/conversation-agent.js', 'frontend/components/skill-manager.js',
            'frontend/assets/desktop-icon.png', 'packaging/assets/app.png',
            'tools/node/node.exe', 'tools/LibreOffice/program/soffice.exe',
            'tools/poppler-24.08.0/Library/bin/pdftoppm.exe',
            'backend/pptgen/assets/deck_renderer.js',
            'backend/pptgen/assets/node_modules/pptxgenjs/package.json']
for name in required:
    if not (runtime / name).is_file():
        raise SystemExit('Missing functional resource: ' + name)
for path in (root/'frontend').glob('*.css'):
    if not (runtime/'frontend'/path.name).is_file() or (runtime/'frontend'/path.name).read_bytes()!=path.read_bytes():
        raise SystemExit('Missing or stale frontend stylesheet: '+path.name)
for path in (root/'frontend/components').glob('*.js'):
    shipped=runtime/'frontend/components'/path.name
    if not shipped.is_file() or shipped.read_bytes()!=path.read_bytes():raise SystemExit('Missing or stale frontend module: '+path.name)

# Every supplied illustration and nested module must match the current working
# tree too: checking only legacy assets silently shipped stale redesigned pages.
frontend_files = []
for folder in ('components', 'assets'):
    for path in (root/'frontend'/folder).rglob('*'):
        if not path.is_file():
            continue
        relative = path.relative_to(root/'frontend')
        shipped = runtime/'frontend'/relative
        if not shipped.is_file() or shipped.read_bytes() != path.read_bytes():
            raise SystemExit('Missing or stale frontend resource: '+relative.as_posix())
        frontend_files.append(relative.as_posix())
gif=runtime/'frontend/assets/chat-reference/robot-speaking.gif'
if gif.read_bytes()!=(root/'frontend/assets/chat-reference/robot-speaking.gif').read_bytes():raise SystemExit('Stale assistant animation staged')
from PIL import Image
with Image.open(gif) as animation:
    if animation.n_frames<2:raise SystemExit('Assistant GIF is not animated')
for name in re.findall(r'href="/static/([^"?]+\.css)(?:\?[^\"]*)?"',(runtime/'frontend/index.html').read_text('utf-8')):
    if not (runtime/'frontend'/name).is_file():raise SystemExit('Broken stylesheet reference: '+name)
if (runtime/'frontend/resume/index.html').read_bytes() != (root/'resume-app/dist/index.html').read_bytes():
    raise SystemExit('Stale resume build staged')
for name in ('index.html','app.js','styles.css','career.css','responsive.css','memory.css',
             'ppt-reference.css','skill-reference.css','components/skill-manager.js','assets/skill-icons.svg','components/ppt.js','components/ppt-presentation.js','assets/ppt-icons.svg',
             'components/chat.js','components/conversation-agent.js'):
    if (runtime/'frontend'/name).read_bytes() != (root/'frontend'/name).read_bytes():
        raise SystemExit('Stale frontend resource staged: ' + name)
icon = (root/'packaging/assets/app.png').read_bytes()
for name in ('packaging/assets/app.png', 'frontend/assets/desktop-icon.png'):
    if (runtime/name).read_bytes() != icon:
        raise SystemExit('Stale desktop icon staged: ' + name)
verify_executable(bundle/'PersonalMemory.exe')
verify_rounding()
# Known local model secrets must not appear in any shipped resource.
secret_file = root/'backend/data/settings.json'
secrets = []
if secret_file.exists():
    config = json.loads(secret_file.read_text(encoding='utf-8'))
    secrets = [c['api_key'].encode() for c in config.values()
               if isinstance(c,dict) and isinstance(c.get('api_key'),str) and len(c['api_key']) > 8]
for path in files:
    if secrets and path.suffix.lower() in {'.json','.js','.mjs','.html','.css','.py','.pyc','.txt','.exe','.pyz'}:
        payload = path.read_bytes()
        if any(secret in payload for secret in secrets):
            raise SystemExit('Local model secret detected in shipped resource')
report = {'ok':True, 'version':VERSION, 'files':len(files),
          'private_data_excluded':True, 'local_secrets_excluded':True,
          'fresh_resume_build':True, 'desktop_icons_verified':True, 'required_resources':required,
          'verified_frontend_resources':len(frontend_files),
          'total_bytes':sum(p.stat().st_size for p in files)}
(root/f'build/bundle-audit-{VERSION}.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))

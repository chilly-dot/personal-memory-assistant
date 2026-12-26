"""Fail closed if private/runtime data were accidentally staged for distribution."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from verify_icons import VERSION, verify_executable, verify_rounding

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--bundle', type=Path, default=root/'dist/PersonalMemory')
bundle = parser.parse_args().bundle.resolve()
private = {'accounts.json', 'local-session.json', 'legacy-claims.json', 'settings.json', 'todos.json', 'vectors.npy', 'agents.sqlite3', 'tasks.sqlite3', 'core.sqlite3', 'todo-alarms.sqlite3', 'ai-usage.sqlite3', 'working-cursors.json', '.env'}
files = [p for p in bundle.rglob('*') if p.is_file()]
bad = [p.relative_to(bundle).as_posix() for p in files
       if p.name in private or p.name.startswith('memories.')
       or any(part in {'profiles','backups','attachments','presentations','promo','.PsnMory'} for part in p.relative_to(bundle).parts)
       or '/backend/data/' in '/' + p.relative_to(bundle).as_posix()]
if bad:
    raise SystemExit('Private data found in bundle: ' + ', '.join(bad))
runtime = bundle / f'pm-{VERSION}-r24'
tls = json.loads((root/'build/python-tls.json').read_text(encoding='utf-8-sig'))
for source in tls.values():
    original = Path(source)
    target = runtime/original.name
    if not target.exists() or hashlib.sha256(original.read_bytes()).digest() != hashlib.sha256(target.read_bytes()).digest():
        raise SystemExit('Python TLS DLL was overwritten by a tool dependency')
import sys
sys.path.insert(0,str(root/'scripts'))
from build_plugins import web_files, owner, BUILTINS
required=['backend/plugin_catalog.json','frontend/components/plugins.js','frontend/plugins.css',
          'frontend/index.html','frontend/app.js','tools/node/node.exe','webview/lib/WebBrowserInterop.x64.dll']
for name in required:
    if not (runtime/name).is_file():
        raise SystemExit('Missing core resource: '+name)
if any((runtime/name).exists() for name in ('frontend/resume','backend/pptgen/assets','tools/LibreOffice','tools/poppler-24.08.0')):
    raise SystemExit('Optional resources in core')
frontend_files=[]
for path,relative in web_files():
    shipped=runtime/'frontend'/relative
    if owner(relative):
        if shipped.exists():raise SystemExit('Plugin resource included: '+str(relative))
        continue
    if not shipped.is_file() or shipped.read_bytes()!=path.read_bytes():
        raise SystemExit('Missing or stale core resource: '+str(relative))
    frontend_files.append(relative.as_posix())
catalog=json.loads((runtime/'backend/plugin_catalog.json').read_text())
tools = runtime/'backend/builtin_tools'
if {p.name for p in tools.iterdir()} != {pid+'.pmplugin' for pid in BUILTINS}:
    raise SystemExit('Unexpected built-in tool set')
for pid in BUILTINS:
    if hashlib.sha256((tools/(pid+'.pmplugin')).read_bytes()).hexdigest()!=catalog[pid]['sha256']:
        raise SystemExit('Built-in digest mismatch: '+pid)
for item in [*catalog.values(), catalog['ppt']['linux']]:
    with (root/'dist/plugins'/item['file']).open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=item['sha256']:
            raise SystemExit('Plugin digest mismatch')
gif=runtime/'frontend/assets/chat-reference/robot-speaking.gif'
if gif.read_bytes()!=(root/'frontend/assets/chat-reference/robot-speaking.gif').read_bytes():raise SystemExit('Stale assistant animation staged')
from PIL import Image
with Image.open(gif) as animation:
    if animation.n_frames<2:raise SystemExit('Assistant GIF is not animated')
for name in re.findall(r'href="/static/([^"?]+\.css)(?:\?[^\"]*)?"',(runtime/'frontend/index.html').read_text('utf-8')):
    if not (runtime/'frontend'/name).is_file():raise SystemExit('Broken stylesheet reference: '+name)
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
          'optional_plugins_excluded':True, 'builtin_tools':len(BUILTINS), 'desktop_icons_verified':True, 'required_resources':required,
          'verified_frontend_resources':len(frontend_files),
          'total_bytes':sum(p.stat().st_size for p in files)}
(root/f'build/bundle-audit-{VERSION}.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))

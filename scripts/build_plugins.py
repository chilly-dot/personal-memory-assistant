"""Build deterministic, digest-pinned official extensions and stage a minimal frontend."""
import argparse
import sys
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'dist/plugins'
SHARED = {'__init__.py','vision.py','illustrations.py','image_config.py'}
sys.path.insert(0,str(ROOT))
from backend.component_registry import BUILTINS, STYLE_GROUPS, WORKSPACES, asset_owner

STYLES = {pid: f'round-{group}.css' for group, members in STYLE_GROUPS.items() for pid in members}
MODULES = {
    **{pid: ['api.'+pid] for pid in sorted(WORKSPACES)},
    'diet': ['diet','diet_chat','diet_personal','diet_reconcile','diet_semantics','diet_ai','diet_tools','diet_backup','api.diet'],
    'career': ['career','resume_appearance','resume_docx','resume_layout','resume_reference',
               'resume_roles','resumegen','job_agent','interview_agent','api.career','api.resume',
               'api.job_agent','api.interview_agent'],
    'ppt': ['api.ppt','pptqa'] + ['pptgen.'+p.stem for p in (ROOT/'backend/pptgen').glob('*.py') if p.name not in SHARED]
}
def stage_builtins(catalog):
    """Ship only the small, catalog-pinned modules. Activation remains per account."""
    target = ROOT/'backend/builtin_tools'
    target.mkdir(exist_ok=True)
    for pid in sorted(BUILTINS):
        item = catalog[pid]
        source = OUT/item['file']
        shipped = target/item['file']
        if shipped.is_file() and shipped.name == pid+'.pmplugin' and shipped.stat().st_size == item['size'] and hashlib.sha256(shipped.read_bytes()).hexdigest() == item['sha256']:
            continue
        if source.name != pid+'.pmplugin' or source.stat().st_size != item['size'] or hashlib.sha256(source.read_bytes()).hexdigest() != item['sha256']:
            raise ValueError('Invalid built-in component: '+pid)
        shutil.copyfile(source, target/source.name)


def owner(path):
    return asset_owner(path.as_posix())


def web_files():
    base = ROOT/'frontend'
    for p in sorted(base.rglob('*')):
        rel = p.relative_to(base)
        if p.is_file() and (rel.parts[0] in ('components','assets','resume') or
                            len(rel.parts)==1 and (p.suffix=='.css' or p.name in ('index.html','app.js'))):
            yield p,rel


def files(plugin, tools, *, linux=False):
    yield ROOT/'extensions'/plugin/'view.html', 'view.html'
    if plugin in WORKSPACES:
        yield ROOT/'extensions'/STYLES.get(plugin,'workspace.css'), 'frontend/'+plugin+'.css'
    for path,rel in web_files():
        if owner(rel)==plugin:
            yield path, 'frontend/'+rel.as_posix()
    for module in MODULES[plugin]:
        path = ROOT/'backend'/module.replace('.','/')
        if path.is_dir():
            for p in sorted(path.iterdir()):
                if p.suffix=='.py' or p.name=='LICENSE':
                    yield p,p.relative_to(ROOT).as_posix()
        else:
            path = path.with_suffix('.py')
            yield path,path.relative_to(ROOT).as_posix()
    if plugin=='ppt':
        for base, prefix in [(ROOT/'backend/pptgen/assets','backend/pptgen/assets'),
                             (tools/'LibreOffice','tools/LibreOffice'),(tools/'poppler-24.08.0','tools/poppler-24.08.0')]:
            if linux and prefix.startswith('tools/'):
                continue
            if not base.is_dir():
                raise RuntimeError('Missing renderer: '+str(base))
            for path in sorted(base.rglob('*')):
                if path.is_file() and '__pycache__' not in path.parts and path.suffix!='.pyc':
                    yield path,prefix+'/'+path.relative_to(base).as_posix()


def build(plugin, tools, *, linux=False):
    target=OUT/(plugin+('-linux' if linux else '')+'.pmplugin')
    tmp=target.with_suffix('.building')
    paths=set()
    with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for file, name in files(plugin, tools, linux=linux):
            if file.is_symlink() or name in paths or file.name in ('.env','accounts.json','settings.json'):
                raise ValueError(name)
            paths.add(name)
            info=zipfile.ZipInfo(name)
            info.compress_type=zipfile.ZIP_DEFLATED
            info._compresslevel=3
            info.create_system=3
            with z.open(info,'w') as to, file.open('rb') as src:
                if file.name == STYLES.get(plugin):
                    to.write((ROOT/'extensions/workspace.css').read_bytes() + b'\n')
                    if file.name not in ('round-two.css', 'round-three.css'):
                        to.write((ROOT/'extensions/round-three.css').read_bytes() + b'\n')
                shutil.copyfileobj(src,to,1024**2)
    if plugin=='career' and 'frontend/resume/index.html' not in paths:
        raise ValueError('Build resume-app first')
    if plugin=='ppt' and 'backend/pptgen/assets/node_modules/pptxgenjs/package.json' not in paths:
        raise ValueError('Install renderer dependencies first')
    tmp.replace(target)
    with target.open('rb') as stream:
        digest=hashlib.file_digest(stream,'sha256').hexdigest()
    print(plugin,target.stat().st_size,len(paths),flush=True)
    return {'sha256':digest,'size':target.stat().st_size,'version':'1.7.0' if plugin=='diet' else '1.1.0' if plugin in ('weekly','inbox','minutes','ledger') else '1.0.0','file':target.name}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--tools',type=Path,default=ROOT/'build/runtime-tools')
    parser.add_argument('--stage',type=Path)
    parser.add_argument('--stage-only',action='store_true')
    parser.add_argument('--excludes',action='store_true')
    parser.add_argument('--only', choices=list(MODULES))
    args=parser.parse_args()
    if args.excludes:
        for modules in MODULES.values():
            for module in modules:
                print('--exclude-module=backend.'+module)
        return
    OUT.mkdir(parents=True, exist_ok=True)
    index=ROOT/'backend/plugin_catalog.json'
    catalog=json.loads(index.read_text('utf-8')) if index.exists() else {}
    for plugin in ([] if args.stage_only else MODULES):
        if args.only and plugin!=args.only:
            continue
        catalog[plugin]=build(plugin,args.tools)
        if plugin=='ppt':
            catalog[plugin]['linux']=build(plugin,args.tools,linux=True)
        index.write_text(json.dumps(catalog,indent=2)+'\n',encoding='utf-8')
    if args.stage:
        stage_builtins(catalog)
        for path,rel in web_files():
            if not owner(rel):
                dest=args.stage/rel
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(path,dest)
    (OUT/'catalog.json').write_text(json.dumps(catalog,indent=2),encoding='utf-8')


if __name__=='__main__':
    main()

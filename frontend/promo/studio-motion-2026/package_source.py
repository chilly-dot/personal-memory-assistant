"""Deliver editable revised film and synthetic assets; application data stays local."""
import hashlib, json, zipfile
from pathlib import Path

studio=Path(__file__).resolve().parent
root=studio.parents[2]
out=root/'dist/promo';out.mkdir(parents=True,exist_ok=True)
archive=out/'PersonalMemory-MotionFilm-2026-editable.zip'
allowed={'.js','.cjs','.py','.html','.md','.json','.png'}
files=[]
for folder in [studio,studio.parent/'studio-2026']:
    files += [p for p in folder.rglob('*') if p.is_file() and p.suffix in allowed and not {'node_modules','__pycache__'}.intersection(p.parts)]
files += [studio.parent/n for n in ['3-strikes.mp3','three.module.js','mp4-muxer.min.js','THREE-LICENSE.txt','MP4-MUXER-LICENSE.txt','beats-60.json']]
files += [root/'frontend/assets/desktop-icon.png']
with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    z.writestr('README.md','新版动态宣传片工程：frontend/promo/studio-motion-2026/README.md\n保持frontend目录结构即可预览和重新导出；其中studio-2026提供既有合成素材与可选界面重捕获脚本。\n不含真实账号、个人资料或模型密钥。\n')
    for p in sorted(set(files)):z.write(p,p.relative_to(root).as_posix())
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    names=z.namelist()
    assert not any('/data/' in n or n.endswith('.mp4') or n.endswith('accounts.json') for n in names)
digest=hashlib.sha256(archive.read_bytes()).hexdigest()
(out/(archive.name+'.sha256')).write_text(digest+'  '+archive.name+'\n',encoding='utf-8')
print(json.dumps({'archive':archive.name,'files':len(names),'bytes':archive.stat().st_size,'sha256':digest}))

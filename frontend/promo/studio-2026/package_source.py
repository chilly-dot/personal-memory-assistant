"""Package a portable, editable film without application accounts or runtime data."""
import hashlib, json, zipfile
from pathlib import Path

studio=Path(__file__).resolve().parent
root=studio.parents[2]
out=root/'dist/promo';out.mkdir(parents=True,exist_ok=True)
archive=out/'PersonalMemory-ProductFilm-2026-editable.zip'
files=[p for p in studio.rglob('*') if p.is_file() and p.suffix in {'.js','.cjs','.py','.html','.md','.json','.png'} and 'node_modules' not in p.parts and '__pycache__' not in p.parts]
files += [root/'frontend/promo'/name for name in ['3-strikes.mp3','three.module.js','mp4-muxer.min.js','THREE-LICENSE.txt','MP4-MUXER-LICENSE.txt','beats-60.json']]
files += [root/'frontend/assets/desktop-icon.png']
with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    z.writestr('README.md','可编辑源工程：请阅读 frontend/promo/studio-2026/README.md。\n包含合成演示素材、音乐及必需的浏览器库；无需真实个人数据或模型密钥即可预览和重新导出。\n重新捕获当前软件界面需完整应用源码和已安装依赖，见分项说明。\n')
    for p in sorted(set(files)):
        z.write(p,p.relative_to(root).as_posix())
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    names=z.namelist()
    assert not any('/data/' in n or 'accounts.json' in n or n.endswith('.mp4') for n in names)
digest=hashlib.sha256(archive.read_bytes()).hexdigest()
(out/(archive.name+'.sha256')).write_text(digest+'  '+archive.name+'\n',encoding='utf-8')
print(json.dumps({'archive':str(archive),'files':len(names),'bytes':archive.stat().st_size,'sha256':digest},ensure_ascii=False))

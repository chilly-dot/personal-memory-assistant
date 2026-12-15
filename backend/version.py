"""Shared release version for the HTTP service and Windows packaging."""
VERSION = "1.0.29"

import hashlib,os,sys
from datetime import datetime,timezone
from pathlib import Path
def _build():
    if getattr(sys,'frozen',False):return {'id':VERSION+'-installed','channel':'installed','started_at':datetime.now(timezone.utc).isoformat(timespec='seconds')}
    root=Path(__file__).resolve().parents[1];paths=[]
    for folder,dirs,files in os.walk(root/'backend'):
        dirs[:]=[d for d in dirs if d not in {'data','tests','__pycache__'}]
        paths.extend(Path(folder)/f for f in files if f.endswith('.py'))
    paths.extend((root/'frontend').glob('*.js'));paths.extend((root/'frontend').glob('*.css'));paths.extend((root/'frontend/components').glob('*.js'));paths.append(root/'frontend/index.html')
    digest=hashlib.sha256()
    for path in sorted(paths):digest.update(path.relative_to(root).as_posix().encode());digest.update(path.read_bytes())
    return {'id':VERSION+'-dev.'+digest.hexdigest()[:12],'source_hash':digest.hexdigest(),'channel':'development','started_at':datetime.now(timezone.utc).isoformat(timespec='seconds')}
BUILD=_build()

"""Explicit download of pinned public model files; never invoked by inference."""
import hashlib,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.team_reranker import FILES,MODEL_ID,REVISION,model_dir


def main():
    import httpx
    target=model_dir();target.mkdir(parents=True,exist_ok=True)
    for name,(remote,expected) in FILES.items():
        path=target/name
        if path.exists():
            with path.open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest()==expected:
                    print(name+': verified',flush=True);continue
        temporary=path.with_suffix('.part');digest=hashlib.sha256();size=0;start=time.monotonic()
        offset=temporary.stat().st_size if temporary.exists() else 0
        if offset>500_000_000:raise RuntimeError('Invalid partial model size')
        headers={'Range':f'bytes={offset}-'} if offset else {}
        with httpx.stream('GET',f'https://huggingface.co/{MODEL_ID}/resolve/{REVISION}/{remote}',headers=headers,follow_redirects=True,timeout=45) as response:
            if response.status_code==206 and offset:
                if not response.headers.get('content-range','').startswith(f'bytes {offset}-'):raise RuntimeError('Invalid download range')
                with temporary.open('rb') as stream:
                    for block in iter(lambda:stream.read(65536),b''):digest.update(block)
                size=offset;mode='ab'
            elif response.status_code==200:mode='wb'
            else:raise RuntimeError('Public model download failed')
            with temporary.open(mode) as stream:
                for block in response.iter_bytes(65536):
                    size+=len(block)
                    if size>500_000_000 or time.monotonic()-start>600:raise RuntimeError('Download budget exceeded')
                    digest.update(block);stream.write(block)
        if digest.hexdigest()!=expected:raise ValueError('Public model checksum mismatch')
        temporary.replace(path);print(name+': verified',flush=True)
    (target/'SOURCE.json').write_text(json.dumps({'model':MODEL_ID,'revision':REVISION,'license':'Apache-2.0',
        'files':{n:v[1] for n,v in FILES.items()}},indent=2),encoding='utf8')


if __name__=='__main__':
    try:main()
    except Exception as error:
        print('Reranker preparation failed: '+type(error).__name__,file=sys.stderr);raise SystemExit(1)

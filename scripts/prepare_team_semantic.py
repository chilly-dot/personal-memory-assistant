"""Download public, pinned model artifacts. Retrieval itself never downloads."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.team_semantic import FILES,MODEL_ID,REVISION,model_dir


def prepare(directory):
    import httpx
    directory.mkdir(parents=True,exist_ok=True)
    for name,(remote,expected) in FILES.items():
        destination=directory/name
        if destination.is_file():
            with destination.open('rb') as file:
                if hashlib.file_digest(file,'sha256').hexdigest()==expected:
                    print(name+': verified',flush=True);continue
        if remote is None:
            from backend.team_semantic_model import prepare_portable
            prepare_portable(directory/'model.onnx',destination)
            print(name+': prepared and verified offline',flush=True);continue
        temporary=directory/(name+'.part');started=time.monotonic();digest=hashlib.sha256();size=0
        url=f'https://huggingface.co/{MODEL_ID}/resolve/{REVISION}/{remote}'
        with httpx.stream('GET',url,follow_redirects=True,timeout=45) as response:
            if response.status_code!=200:raise RuntimeError(f'{name}: download status {response.status_code}')
            with temporary.open('wb') as file:
                for block in response.iter_bytes(65536):
                    if time.monotonic()-started>600 or size+len(block)>150_000_000:
                        raise RuntimeError(name+': download budget exceeded')
                    file.write(block);digest.update(block);size+=len(block)
        if digest.hexdigest()!=expected:raise RuntimeError(name+': checksum mismatch')
        temporary.replace(destination);print(name+': verified',flush=True)
    (directory/'SOURCE.json').write_text(json.dumps({'model':MODEL_ID,'revision':REVISION,'license':'MIT',
        'source':f'https://huggingface.co/{MODEL_ID}/tree/{REVISION}',
        'sha256':{name:expected for name,(_,expected) in FILES.items()}},indent=2),encoding='utf-8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,default=model_dir());args=parser.parse_args()
    try:prepare(args.output.resolve())
    except Exception as error:
        # Redirect exceptions can contain signed URLs. Do not print them.
        print('Model setup failed ('+type(error).__name__+'); existing verified files were preserved.',file=sys.stderr)
        raise SystemExit(1)

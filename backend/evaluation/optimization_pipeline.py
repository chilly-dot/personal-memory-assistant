"""Sequential final evaluation jobs, preserving every earlier candidate result."""
import json
import subprocess
import sys
import time
from pathlib import Path
from .optimization_benchmark import BASE,ROOT,load,save


def main():
    # A pre-existing old-code baseline replay is allowed to finish first, keeping
    # one local benchmark worker at a time. Network-only embedding may overlap.
    start=time.monotonic()
    while not (BASE/'baseline/prospective/completed.json').exists():
        if time.monotonic()-start>1200:raise RuntimeError('Earlier baseline replay did not complete')
        time.sleep(5)
    while not (BASE/'embedding-cache/embedding-requests.json').exists():time.sleep(1)
    jobs=[['run','--variant','optimized-final','--split','original'],
          ['run','--variant','optimized-final','--split','prospective'],
          ['run','--variant','baseline-timing','--split','original','--source-root',str(BASE/'baseline-source'),'--sample','40','--timing-only'],
          ['run','--variant','optimized-final','--split','confirmation','--scales','1000,10000'],
          ['run','--variant','baseline','--split','confirmation','--scales','1000,10000','--source-root',str(BASE/'baseline-source')]]
    events=[]
    for i,args in enumerate(jobs):
        from .ranking_benchmark import source_hashes
        if source_hashes()!=load(BASE/'optimization-policy-frozen.json')['source_sha256']:raise ValueError('Frozen code changed before job')
        label='-'.join([args[2],args[4]]);print('Starting '+label,flush=True)
        begin=time.monotonic()
        with (BASE/(label+'.log')).open('w',encoding='utf-8') as out:
            result=subprocess.run([sys.executable,'-m','backend.evaluation.optimization_benchmark',*args],cwd=ROOT,stdout=out,stderr=subprocess.STDOUT)
        events.append({'job':args,'returncode':result.returncode,'seconds':time.monotonic()-begin})
        save(BASE/'pipeline-status.json',{'jobs':events,'finished':False})
        if result.returncode:raise RuntimeError('Evaluation job failed: '+label)
    save(BASE/'pipeline-status.json',{'jobs':events,'finished':True});print('All final jobs completed',flush=True)


if __name__=='__main__':main()

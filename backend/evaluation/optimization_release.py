"""Final frozen-code replays after mechanical regression fixes."""
import subprocess
import sys
import time
from .optimization_benchmark import BASE,ROOT,load,save


def main():
    start=time.monotonic()
    while not (BASE/'baseline/confirmation/completed.json').exists():
        if time.monotonic()-start>1200:raise RuntimeError('Baseline confirmation did not finish')
        time.sleep(5)
    events=[]
    for split,scales in (('original','100,1000,5000,10000'),('prospective','100,1000,5000,10000'),('confirmation','1000,10000')):
        from .ranking_benchmark import source_hashes
        if source_hashes()!=load(BASE/'optimization-policy-frozen.json')['source_sha256']:raise ValueError('Production changed')
        begin=time.monotonic();print('Final replay '+split,flush=True)
        with (BASE/f'release-{split}.log').open('w',encoding='utf-8') as out:
            r=subprocess.run([sys.executable,'-m','backend.evaluation.optimization_benchmark','run','--variant','optimized-release','--split',split,'--scales',scales],cwd=ROOT,stdout=out,stderr=subprocess.STDOUT)
        events.append({'split':split,'seconds':time.monotonic()-begin,'returncode':r.returncode});save(BASE/'release-status.json',{'finished':False,'jobs':events})
        if r.returncode:raise RuntimeError('Failed final replay: '+split)
    save(BASE/'release-status.json',{'finished':True,'jobs':events});print('Final replays complete',flush=True)


if __name__=='__main__':main()

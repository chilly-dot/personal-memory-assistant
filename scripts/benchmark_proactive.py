"""Isolated 100/1000/10000-memory suggestion snapshots and cooled checks; zero model calls."""
import argparse,asyncio,json,os,statistics,subprocess,sys,tempfile,time
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]


def worker(args):
    sys.path.insert(0,str(ROOT))
    from backend.proactive import SuggestionService,milliseconds
    from backend.runtime_paths import ROOT_DATA_DIR
    from backend.memory.schema import MemoryItem
    assert ROOT_DATA_DIR.resolve().is_relative_to(ROOT/'build')
    now=datetime.fromisoformat('2026-12-04T10:00:00+08:00');report=[]
    for n in (100,1000,10000):
        service=SuggestionService(ROOT_DATA_DIR/str(n));old=milliseconds(now-timedelta(days=100));recent=milliseconds(now-timedelta(days=1))
        rows=[MemoryItem(id='noise-'+str(i),memory_type='semantic',storage_tier='long',text='过去的菜谱和普通生活记录 '+str(i),metadata={'topic':'菜谱'},created_at=old,updated_at=old).model_dump() for i in range(n-1)]
        rows.append(MemoryItem(id='current',memory_type='semantic',storage_tier='long',text='正在开发个人记忆助手RAG项目，准备核验检索效果',metadata={'topic':'个人记忆助手'},created_at=recent,updated_at=recent).model_dump());service.db.replace('semantic.long',rows)
        with patch('backend.config.Config.get_llm_cfg',return_value={}):
            t=time.perf_counter();data=asyncio.run(service.check(now));initial=(time.perf_counter()-t)*1000
            times=[];cooled=[]
            for _ in range(12):
                t=time.perf_counter();service.snapshot(now);times.append((time.perf_counter()-t)*1000)
                t=time.perf_counter();asyncio.run(service.check(now+timedelta(minutes=1)));cooled.append((time.perf_counter()-t)*1000)
        report.append({'records':n,'cards':len(data['items']),'initial_check_ms':initial,
                       'snapshot_p50_ms':statistics.median(times),'snapshot_p95_ms':max(times),
                       'cooled_check_p50_ms':statistics.median(cooled),'cooled_check_p95_ms':max(cooled),'runs':12})
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps({'paid_calls':0,'samples':report,'limits':['Local short serial benchmark; other regression processes may compete for CPU/I/O.','Not an end-to-end model-latency or multi-machine benchmark.']},ensure_ascii=False,indent=2),encoding='utf-8')
    print(args.output)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--worker',action='store_true');args=p.parse_args()
    if args.worker:worker(args);return
    if args.output.exists():raise SystemExit('Use a new report path')
    with tempfile.TemporaryDirectory(prefix='proactive-performance-',dir=ROOT/'build') as folder:
        env={**os.environ,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_APP_HOME':folder,'PM_SKILLS_DIR':str(Path(folder)/'skills'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
        subprocess.run([sys.executable,str(Path(__file__).resolve()),'--worker','--output',str(args.output.resolve())],cwd=ROOT,env=env,check=True,timeout=300)


if __name__=='__main__':main()

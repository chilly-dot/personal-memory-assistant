"""Run the relevant regression suite under fresh, disposable local data paths."""
import argparse,os,subprocess,sys,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/memory-round2';OUT.mkdir(parents=True,exist_ok=True)
parser=argparse.ArgumentParser();parser.add_argument('--focused',action='store_true');args=parser.parse_args()
tests=['test_memory_evolution','test_drag_merge'] if args.focused else ['test_memory_evolution','test_retrieval_round2','test_conversation_agent','test_memory_categories','test_proactive','test_recycle_and_conflicts','test_backup_export','test_todo_alarms','test_stream_reliability','test_streamed_chat']
with tempfile.TemporaryDirectory(prefix='memory-final-tests-',dir=ROOT/'build') as folder:
 env={**os.environ,'PM_APP_HOME':folder,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
 path=OUT/('backend-focused.log' if args.focused else 'backend-final.log')
 with path.open('w',encoding='utf-8') as log:
  result=subprocess.run([sys.executable,'-m','pytest',*[f'backend/tests/{t}.py' for t in tests],'-q','--disable-warnings'],cwd=ROOT,env=env,stdout=log,stderr=log)
 print(path.read_text('utf-8')[-500:]);sys.exit(result.returncode)

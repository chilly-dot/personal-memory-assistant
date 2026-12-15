"""History regression under isolated temporary paths; no paid transport."""
import os,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/history-memory';OUT.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(prefix='history-tests-',dir=ROOT/'build') as folder:
 env={**os.environ,'PM_APP_HOME':folder,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
 tests=['test_conversation_history'] if '--focused' in sys.argv else ['test_conversation_history','test_routines','test_goals','test_conversation_agent','test_stream_reliability','test_streamed_chat','test_backup_export','test_accounts','test_ai_controls','test_ai_quality_gate','test_automatic_agent','test_agent_reliability','test_memory_evolution']
 path=OUT/('backend-focused.log' if '--focused' in sys.argv else 'backend-final.log')
 with path.open('w',encoding='utf-8') as log:r=subprocess.run([sys.executable,'-m','pytest',*[f'backend/tests/{t}.py' for t in tests],'-q','--disable-warnings'],cwd=ROOT,env=env,stdout=log,stderr=log)
 print(path.read_text('utf-8')[-18000:]);sys.exit(r.returncode)

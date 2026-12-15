"""Fourth-round regression under isolated temporary account paths."""
import os,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/routines-round4';OUT.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(prefix='routine-tests-',dir=ROOT/'build') as folder:
 env={**os.environ,'PM_APP_HOME':folder,'PM_DATA_DIR':str(Path(folder)/'data'),'PM_SKILLS_DIR':str(Path(folder)/'skills'),'LOCALAPPDATA':str(Path(folder)/'local'),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
 tests=['test_routines'] if '--focused' in sys.argv else ['test_routines','test_goals','test_conversation_agent','test_proactive','test_backup_export','test_stream_reliability','test_streamed_chat']
 path=OUT/('backend-focused.log' if '--focused' in sys.argv else 'backend-final.log')
 with path.open('w',encoding='utf-8') as log:result=subprocess.run([sys.executable,'-m','pytest',*[f'backend/tests/{t}.py' for t in tests],'-q','--disable-warnings'],cwd=ROOT,env=env,stdout=log,stderr=log)
 print(path.read_text('utf-8')[-6000:]);sys.exit(result.returncode)

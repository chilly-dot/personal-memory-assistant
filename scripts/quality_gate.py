"""Fail-closed local/CI release gate. All runtime data goes to a disposable directory."""
import argparse,hashlib,json,os,shutil,subprocess,sys,tempfile,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'build/quality'
REPORT=OUT/'gate.json'
def fingerprint():
    paths=[]
    for folder in ('backend','frontend','resume-app','scripts','qa','packaging','extensions','.github'):
        # Prune before descent: rglob visits every installed dependency even
        # when its files are discarded later, stalling checks on large trees.
        for directory, children, files in os.walk(ROOT/folder, followlinks=False):
            base=Path(directory)
            children[:]=[name for name in children
                if name not in {'node_modules','__pycache__','.venv','data'}
                and not (base/name).is_symlink()
                and (base/name).relative_to(ROOT).parts[:2] not in {
                    ('frontend','resume'),('packaging','assets'),('resume-app','dist')}]
            for name in files:
                p=base/name
                if p.is_file() and p.suffix in {'.py','.js','.mjs','.cjs','.ts','.vue','.css','.html','.json','.png','.gif','.svg','.woff2','.txt','.ps1','.iss','.yml','.yaml','.pmplugin'}:paths.append(p)
    h=hashlib.sha256()
    for p in sorted(paths):h.update(p.relative_to(ROOT).as_posix().encode());h.update(p.read_bytes())
    model=Path(os.environ.get('PM_TEAM_MODEL_DIR') or ROOT/'models/team-e5')
    for name in ('model.onnx','tokenizer.json','model-portable.onnx'):
        p=model/name;h.update(name.encode())
        if p.is_file():
            with p.open('rb') as stream:h.update(hashlib.file_digest(stream,'sha256').digest())
    reranker=Path(os.environ.get('PM_TEAM_RERANK_MODEL_DIR') or ROOT/'models/team-reranker')
    for name in ('model.onnx','tokenizer.json'):
        p=reranker/name;h.update(('reranker/'+name).encode())
        if p.is_file():
            with p.open('rb') as stream:h.update(hashlib.file_digest(stream,'sha256').digest())
    return h.hexdigest()

SHARDS = ('backend-1','backend-2','backend-3','backend-4')
SUITES = ('ui',*SHARDS,'evaluations','retrieval','ranking')


def group(name, fast_checks):
    if name in fast_checks:return 'ui'
    if name=='backend':return 'backend'
    if name in ('team-rank-stability','team-vector-cache','team-reranker','team-concurrency'):return 'ranking'
    if name.startswith('team-'):return 'retrieval'
    return 'evaluations'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--verify-existing',action='store_true')
    parser.add_argument('--suite', choices=('all',*SUITES), default='all')
    args=parser.parse_args()
    # Partial reports cannot authorize a release build, even on a shared runner.
    report=REPORT if args.suite=='all' else OUT/f'gate-{args.suite}.json'
    OUT.mkdir(parents=True,exist_ok=True)
    if args.verify_existing:
        value=json.loads(REPORT.read_text(encoding='utf-8'))
        if value.get('suite')!='all' or value.get('status')!='passed' or value.get('source_sha256')!=fingerprint():raise SystemExit('Release blocked: missing/failed/stale quality gate. Run scripts/quality_gate.py again.')
        print('Quality gate matches current sources');return
    result={'suite':args.suite,'status':'running','source_sha256':fingerprint(),'checks':[],'paid_model_calls':False}
    def save():report.write_text(json.dumps(result,indent=2),encoding='utf-8')
    save()
    npm=shutil.which('npm.cmd' if sys.platform=='win32' else 'npm')
    node=shutil.which('node')
    if not npm or not node:raise SystemExit('Node and npm are required')
    temporary=tempfile.TemporaryDirectory(prefix='gate-',dir=ROOT/'build')
    home=Path(temporary.name).resolve();assert home.is_relative_to((ROOT/'build').resolve())
    env={**os.environ,'PM_DATA_DIR':str(home/'data'),'PM_SKILLS_DIR':str(home/'skills'),'PM_APP_HOME':str(home),'LOCALAPPDATA':str(home/'local'),'PM_TEAM_PREWARM':'off'}
    run_stamp=str(time.time_ns())
    steps=[('backend',[sys.executable,'-m','unittest','discover','-s','backend/tests']),
           ('todo-alarms',[sys.executable,'scripts/evaluate_todo_alarms.py','--output',str(OUT/'todo-alarms'/run_stamp),'--check']),
           ('proactive-suggestions',[sys.executable,'scripts/evaluate_proactive.py','--output',str(OUT/'proactive-suggestions'/run_stamp),'--check']),
           ('ai-evaluation',[sys.executable,'scripts/evaluate_ai_controls.py']),
           ('agent-reliability',[sys.executable,'scripts/evaluate_agent_reliability.py','--check','--output','build/quality/agent-reliability']),
           ('team-rag',[sys.executable,'scripts/evaluate_team_rag.py','--output','build/quality/team-rag','--check',
                        '--semantic-model',str(Path(os.environ.get('PM_TEAM_MODEL_DIR') or ROOT/'models/team-e5'))]),
           ('team-cross-language',[sys.executable,'scripts/evaluate_team_cross_language.py','--output','build/quality/team-cross-language','--check']),
           ('team-language-challenge',[sys.executable,'scripts/evaluate_team_cross_language.py','--challenge',
                                       '--output','build/quality/team-language-challenge','--check']),
           ('team-rank-stability',[sys.executable,'scripts/evaluate_team_rank_stability.py',
                                  '--output','build/quality/team-rank-stability','--check']),
           ('team-vector-cache',[sys.executable,'scripts/evaluate_team_vector_cache.py','--output','build/quality/team-vector-cache']),
           ('team-reranker',[sys.executable,'scripts/evaluate_team_reranker.py','--check','--output','build/quality/team-reranker']),
           ('team-concurrency',[sys.executable,'scripts/evaluate_team_concurrency.py','--scales','1000','--workers','1,4,8,16',
                                '--output','build/quality/team-concurrency','--check']),
           ('markdown',[node,'--test',*map(str,sorted((ROOT/'frontend/tests').glob('*.test.mjs')))]),
           ('resume-output',[npm,'--prefix','resume-app','run','test:resume-output']),
           ('ai-worker',[npm,'--prefix','resume-app','run','test:ai-worker']),
           ('resume-build',[npm,'--prefix','resume-app','run','build']),
           ('visual',[sys.executable,'scripts/visual_regression.py']),
           ('todo-alarm-ui',[sys.executable,'scripts/check_todo_alarms.py']),
           ('proactive-ui',[sys.executable,'scripts/check_proactive.py']),
           ('assistant-avatar-ui',[sys.executable,'scripts/check_assistant_avatar.py'])]
    # Catch build/UI contract failures before the costly complete backend suite.
    # All checks and the final whole-source fingerprint remain mandatory.
    fast_checks={'markdown','resume-output','ai-worker','resume-build','visual','todo-alarm-ui','proactive-ui','assistant-avatar-ui'}
    steps=[step for step in steps if step[0] in fast_checks]+[step for step in steps if step[0] not in fast_checks]
    if args.suite in SHARDS:
        # Keep whole modules (and their setUpModule/tearDownModule) together.
        modules=sorted(p.stem for p in (ROOT/'backend/tests').glob('test*.py'))
        selected=modules[SHARDS.index(args.suite)::len(SHARDS)]
        if not selected:raise RuntimeError('Empty backend partition')
        result.update(modules=selected, discovered_modules=len(modules))
        env['PYTHONPATH']=os.pathsep.join([str(ROOT/'backend/tests'),str(ROOT)])
        steps=[('backend',[sys.executable,'-m','unittest','-v',*selected])]
    elif args.suite!='all':
        steps=[step for step in steps if group(step[0],fast_checks)==args.suite]
        if not steps:raise RuntimeError('Empty quality suite')
    try:
        from backend.team_semantic import available
        if not available():raise RuntimeError('Install backend/requirements-semantic.txt and run scripts/prepare_team_semantic.py before the full quality gate')
        from backend.team_reranker import available as reranker_available
        if not reranker_available():raise RuntimeError('Prepare the pinned public local reranker before the full quality gate')
        for name,command in steps:
            start=time.monotonic()
            print('Checking '+name,flush=True)
            with (OUT/(name+'.log')).open('w',encoding='utf-8') as log:
                # The full fixed large-corpus RAG check took 2239s on the prior
                # verified release. Give it a bounded hour; keep all thresholds.
                completed=subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=log,timeout=5400 if name=='backend' else 3600 if name=='team-rag' else 1800)
            result['checks'].append({'name':name,'passed':completed.returncode==0,'seconds':round(time.monotonic()-start,2)});save()
            if completed.returncode:raise RuntimeError(name+' failed; see build/quality/'+name+'.log')
        if result['source_sha256']!=fingerprint():raise RuntimeError('Source files changed during tests; rerun the gate')
        result['status']='passed';save();print(f'Quality checks passed ({args.suite})',flush=True)
    except BaseException:
        result['status']='failed';save();raise
    finally:temporary.cleanup()

if __name__=='__main__':main()

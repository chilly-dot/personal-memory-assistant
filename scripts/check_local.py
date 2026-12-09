"""Free isolated local checks, separate from the full model/visual/release quality gate."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CORE = ['test_ocr', 'test_semantic_review', 'test_core_journey', 'test_accounts',
        'test_todos', 'test_document_evidence', 'test_agent_reliability', 'test_deployment_round5',
        'test_retrieval_round2', 'test_retrieval_optimization', 'test_local_embedding',
        'test_local_checks', 'test_client_doctor', 'test_diet']
CHECK_NAMES = ['backend', 'https-client', 'frontend', 'resume-output', 'resume-ai-worker', 'resume-build', 'http-smoke']


def fingerprint():
    from scripts.quality_gate import fingerprint as source_fingerprint
    return source_fingerprint()


def verify_report(value):
    checks = value.get('checks', [])
    return (value.get('status') == 'passed' and value.get('source_sha256') == fingerprint()
            and value.get('required_checks') == CHECK_NAMES
            and [row.get('name') for row in checks] == value['required_checks']
            and all(row.get('status') == 'passed' and row.get('passed') is True for row in checks))


def run_step(name, command, out, env, timeout=1800):
    started = time.monotonic()
    row = {'name': name, 'passed': False, 'status': 'failed', 'log': name + '.log'}
    with (out / row['log']).open('x', encoding='utf-8') as log:
        try:
            completed = subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=log, timeout=timeout)
            row.update(returncode=completed.returncode, passed=completed.returncode == 0,
                       status='passed' if completed.returncode == 0 else 'failed')
        except subprocess.TimeoutExpired:
            row['status'] = 'timeout'
            log.write('\nCheck exceeded its time limit.\n')
        except OSError as error:
            row['error_type'] = type(error).__name__
            log.write('\nUnable to start check: ' + type(error).__name__ + '\n')
    row['seconds'] = round(time.monotonic() - started, 2)
    return row


def smoke(env, log_path=None, ready_timeout=90):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    with ExitStack() as stack:
        log = stack.enter_context(Path(log_path).open('x', encoding='utf-8') if log_path else tempfile.TemporaryFile())
        if log_path:
            log.write(f'Isolated loopback HTTP startup; readiness deadline {ready_timeout}s.\n')
            log.flush()
        started = time.monotonic()
        process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'backend.main:app',
                                    '--host', '127.0.0.1', '--port', str(port)],
                                   cwd=ROOT, env=env, stdout=log, stderr=log)
        try:
            opener = build_opener(ProxyHandler({}))
            base = f'http://127.0.0.1:{port}'
            deadline = started + ready_timeout
            while True:
                try:
                    with opener.open(base + '/health', timeout=2) as response:
                        health = json.load(response)
                    if health.get('status') != 'ok': raise RuntimeError('Invalid health response')
                    break
                except OSError:
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError('Temporary server did not become healthy') from None
                    time.sleep(.2)
            for path in ('/', '/static/components/importer.js', '/resume/'):
                with opener.open(base + path, timeout=5) as response:
                    if response.status != 200 or not response.read(100):
                        raise RuntimeError('Missing static application resource: ' + path)
            return {'health': health, 'http_resources': 3, 'loopback_only': True,
                    'startup_deadline_seconds': ready_timeout,
                    'total_seconds': round(time.monotonic() - started, 2)}
        finally:
            process.terminate()
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--full-backend', action='store_true')
    parser.add_argument('--verify-existing', type=Path, metavar='REPORT')
    args = parser.parse_args()
    if args.verify_existing:
        value = json.loads(args.verify_existing.read_text(encoding='utf-8'))
        if not verify_report(value): raise SystemExit('Report is failed, incomplete or stale; rerun checks.')
        print('Report matches current sources; scope: local checks only')
        return 0
    if sys.version_info < (3, 11): parser.error('Python 3.11+ required')
    node = shutil.which('node')
    npm = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
    if not node or not npm: parser.error('Node and npm required; run scripts/setup-dev.ps1 first')
    out = ROOT / 'build/local-check' / str(time.time_ns())
    out.mkdir(parents=True)
    result = {'status': 'running', 'scope': 'local development, not full release gate',
              'paid_calls': False, 'checks': [], 'source_sha256': fingerprint(),
              'full_backend': args.full_backend}
    report = out / 'report.json'
    def save(): report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    save()
    with tempfile.TemporaryDirectory(prefix='local-check-', dir=ROOT / 'build') as folder:
        runtime = Path(folder)
        env = {**os.environ, 'PM_DATA_DIR': str(runtime / 'data'), 'PM_SKILLS_DIR': str(runtime / 'skills'),
               'PM_APP_HOME': folder, 'LOCALAPPDATA': str(runtime / 'local'),
               'PM_TEAM_PREWARM': 'off', 'PYTHONIOENCODING': 'utf-8'}
        backend = ([sys.executable, '-m', 'unittest', 'discover', '-s', 'backend/tests'] if args.full_backend
                   else [sys.executable, '-m', 'unittest', *['backend.tests.' + name for name in CORE]])
        steps = [('backend', backend),
                 ('https-client', [sys.executable, 'scripts/check_https.py', '--output', str(out / 'https-result.json')]),
                 ('frontend', [node, '--test', *map(str, sorted((ROOT / 'frontend/tests').glob('*.test.mjs')))]),
                 ('resume-output', [npm, '--prefix', 'resume-app', 'run', 'test:resume-output']),
                 ('resume-ai-worker', [npm, '--prefix', 'resume-app', 'run', 'test:ai-worker']),
                 ('resume-build', [npm, '--prefix', 'resume-app', 'run', 'build'])]
        result['required_checks'] = [name for name, _ in steps] + ['http-smoke']
        save()
        try:
            for name, command in steps:
                print('Checking ' + name, flush=True)
                result['checks'].append(run_step(name, command, out, env))
                save()
            http = {'name': 'http-smoke', 'passed': False, 'status': 'skipped', 'log': 'http-smoke.log'}
            if result['checks'][-1]['passed']:
                try:
                    shutil.copytree(ROOT / 'resume-app/dist', ROOT / 'frontend/resume', dirs_exist_ok=True)
                    print('Checking temporary HTTP server', flush=True)
                    result['http_smoke'] = smoke(env, out / http['log'])
                    http.update(passed=True, status='passed')
                except Exception as error:
                    http.update(status='failed', error_type=type(error).__name__)
                    if isinstance(error, RuntimeError): http['detail'] = str(error)
                    if not (out / http['log']).exists():
                        (out / http['log']).write_text('Unable to prepare HTTP resources: ' + type(error).__name__, encoding='utf-8')
            else:
                http['reason'] = 'resume-build did not pass'
            result['checks'].append(http)
            result['sources_unchanged'] = result['source_sha256'] == fingerprint()
            result['status'] = 'passed' if result['sources_unchanged'] and all(row['passed'] for row in result['checks']) else 'failed'
            save()
        except BaseException:
            result['status'] = 'failed'
            save()
            raise
    print(result['status'] + '; report: ' + str(report))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__': raise SystemExit(main())

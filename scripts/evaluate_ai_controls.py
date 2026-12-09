"""Reproducible offline AI controls + actual lexical retrieval, never a paid call.

Contract tests use scripted model decisions. Their pass rate is not model task
success, answer faithfulness, production latency or a real bill estimate.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TESTS = ['backend.tests.test_ai_controls', 'backend.tests.test_automatic_agent',
         'backend.tests.test_task_recovery', 'backend.tests.test_todo_notice_reliability',
         'backend.tests.test_ppt_checkpoints', 'backend.tests.test_general_tools']
ALLOWED_PLATFORM_SKIPS = {
    'backend.tests.test_general_tools.GeneralToolsTests.test_symlink_escape_blocked',
    'backend.tests.test_ai_controls.KeyProtectionTests.test_real_windows_dpapi_at_rest_and_reload',
}


def retrieval_acceptance(report, baseline):
    failures = []
    if report['dataset_sha256'] != baseline['dataset_sha256']:
        failures.append('Frozen dataset changed; review labels and thresholds explicitly')
    mode = report['modes'][baseline['mode']]
    for name, minimum in baseline['minimum_at_5'].items():
        if mode['at_k']['5'][name] + 1e-12 < minimum:
            failures.append(f'{name}@5 below frozen minimum {minimum}')
    if mode['unanswerable_nonempty_rate'] > baseline['max_unanswerable_nonempty_rate'] + 1e-12:
        failures.append('Unanswerable false retrieval above frozen maximum')
    return {'passed': not failures, 'baseline_version': baseline['version'], 'failures': failures,
            'at_5': mode['at_k']['5'], 'unanswerable_nonempty_rate': mode['unanswerable_nonempty_rate']}


def controls_worker(output):
    import unittest
    records = []
    class Measured(unittest.TextTestResult):
        def startTest(self, test):
            self.started = time.perf_counter(); self.row = {'id': test.id(), 'result': 'running'}
            super().startTest(test)
        def addSuccess(self, test): self.row['result']='passed'; super().addSuccess(test)
        def addFailure(self, test, err): self.row['result']='failed'; super().addFailure(test, err)
        def addError(self, test, err): self.row['result']='error'; super().addError(test, err)
        def addSkip(self, test, reason): self.row['result']='skipped'; super().addSkip(test, reason)
        def stopTest(self, test):
            self.row['duration_ms'] = round((time.perf_counter()-self.started)*1000, 2)
            records.append(self.row); super().stopTest(test)
    result=unittest.TextTestRunner(verbosity=2,resultclass=Measured).run(unittest.defaultTestLoader.loadTestsFromNames(TESTS))
    (output/'controls-cases.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
    raise SystemExit(0 if result.wasSuccessful() else 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='build/ai-round3')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    output = Path(args.output).resolve()
    if not output.is_relative_to(ROOT / 'build'):
        raise SystemExit('Evaluation output must be inside build/')
    output.mkdir(parents=True, exist_ok=True)
    if args.worker:
        controls_worker(output)
    from scripts.quality_gate import fingerprint
    started_source = fingerprint()
    with tempfile.TemporaryDirectory(prefix='ai-evaluation-', dir=ROOT / 'build') as temporary:
        env = {**os.environ, 'PM_DATA_DIR': str(Path(temporary)/'data'),
               'PM_SKILLS_DIR': str(Path(temporary)/'skills'), 'PM_APP_HOME': temporary,
               'PYTHONIOENCODING': 'utf-8'}
        with (output / 'controls.log').open('w', encoding='utf-8') as stream:
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--output', str(output), '--worker'], cwd=ROOT, env=env, stdout=stream, stderr=stream, timeout=180)
        rows = json.loads((output/'controls-cases.json').read_text()) if (output/'controls-cases.json').exists() else []
        with (output/'retrieval.log').open('w', encoding='utf-8') as stream:
            retrieval = subprocess.run([sys.executable, '-m', 'backend.evaluation.rag', '--output', str(output/'retrieval')], cwd=ROOT, env=env, stdout=stream, stderr=stream, timeout=180)
    baseline = json.loads((ROOT/'qa/ai-quality-baseline.json').read_text(encoding='utf-8'))
    acceptance = retrieval_acceptance(json.loads((output/'retrieval/results.json').read_text(encoding='utf-8')), baseline) if retrieval.returncode == 0 else {'passed': False}
    controls_passed = result.returncode == 0 and bool(rows) and all(
        r['result'] == 'passed' or (r['result'] == 'skipped' and r['id'] in ALLOWED_PLATFORM_SKIPS) for r in rows)
    passed = controls_passed and acceptance['passed'] and fingerprint() == started_source
    report = {'version': 'ai-round3-v1', 'created_at': datetime.now(timezone.utc).isoformat(),
              'passed': passed, 'source_sha256': started_source, 'paid_model_calls': False,
              'controls': {'passed': controls_passed, 'total': len(rows), 'rows': rows,
                           'skipped': sum(r['result']=='skipped' for r in rows),
                           'scope': 'Production validators, policy, storage and runners; scripted model decisions and synthetic private data'},
              'retrieval': {'passed': retrieval.returncode == 0, 'report': 'retrieval/results.json',
                            'scope': 'Existing frozen 44-query synthetic corpus, actual production lexical retrieval; no real embedding network'},
              'not_measured': ['real model task completion', 'semantic answer faithfulness', 'production bill',
                               'large-scale vector recall', 'model price comparison'],
              'quality_versions': {'evidence': 'evidence-policy-v1', 'budget': 'ai-controls-v1'},
              'retrieval_acceptance': acceptance,
              'pricing': 'User supplied per-million-token estimates only; unset prices remain unknown.'}
    (output/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': passed, 'report': str(output/'report.json')}, ensure_ascii=False))
    raise SystemExit(0 if passed else 1)


if __name__ == '__main__':
    main()

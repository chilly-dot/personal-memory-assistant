import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import check_local as checks


class LocalCheckTests(unittest.TestCase):
    def test_http_startup_failure_preserves_real_child_log(self):
        real_popen = subprocess.Popen
        def crash(command, **options):
            return real_popen([checks.sys.executable, '-c',
                "import sys; print('synthetic startup failure', flush=True); sys.exit(3)"], **options)
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / 'http.log'
            with patch.object(checks.subprocess, 'Popen', side_effect=crash):
                with self.assertRaisesRegex(RuntimeError, 'did not become healthy'):
                    checks.smoke(dict(checks.os.environ), log, ready_timeout=10)
            self.assertIn('synthetic startup failure', log.read_text(encoding='utf-8'))

    def test_source_fingerprint_excludes_dependencies_but_tracks_runtime_and_models(self):
        from scripts import quality_gate
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('backend', 'qa/node_modules/dependency', 'frontend/resume', 'models/team-e5'):
                (root / name).mkdir(parents=True)
            source = root / 'backend/runtime.py'; source.write_text('first')
            with patch.object(quality_gate, 'ROOT', root), patch.dict(checks.os.environ, {
                    'PM_TEAM_MODEL_DIR': str(root / 'models/team-e5'), 'PM_TEAM_RERANK_MODEL_DIR': str(root / 'models/team-reranker')}):
                first = quality_gate.fingerprint()
                (root / 'qa/node_modules/dependency/ignored.js').write_text('dependency')
                (root / 'frontend/resume/ignored.js').write_text('generated')
                self.assertEqual(first, quality_gate.fingerprint())
                source.write_text('second')
                second = quality_gate.fingerprint()
                self.assertNotEqual(first, second)
                (root / 'models/team-e5/model.onnx').write_bytes(b'synthetic model')
                self.assertNotEqual(second, quality_gate.fingerprint())

    def test_failed_timed_out_and_unavailable_commands_are_recorded(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            cases = [('failure', subprocess.CompletedProcess([], 2), 'failed'),
                     ('timeout', subprocess.TimeoutExpired([], 1), 'timeout'),
                     ('missing', FileNotFoundError('synthetic'), 'failed')]
            for name, outcome, expected in cases:
                options = {'side_effect': outcome} if isinstance(outcome, Exception) else {'return_value': outcome}
                with patch.object(checks.subprocess, 'run', **options):
                    row = checks.run_step(name, ['synthetic'], out, {}, 1)
                self.assertFalse(row['passed'])
                self.assertEqual(row['status'], expected)
                self.assertTrue((out / row['log']).is_file())
            # A failed check does not prevent an independent check, and logs cannot be overwritten.
            with patch.object(checks.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)):
                self.assertTrue(checks.run_step('next', ['synthetic'], out, {})['passed'])
                with self.assertRaises(FileExistsError): checks.run_step('next', [], out, {})

    def test_verification_rejects_stale_incomplete_and_skipped_reports(self):
        value = {'status': 'passed', 'source_sha256': 'current', 'required_checks': checks.CHECK_NAMES,
                 'checks': [{'name': name, 'status': 'passed', 'passed': True} for name in checks.CHECK_NAMES]}
        with patch.object(checks, 'fingerprint', return_value='current'):
            self.assertTrue(checks.verify_report(value))
            for changes in ({'status': 'running'}, {'source_sha256': 'old'}, {'checks': []},
                            {'required_checks': []}, {'checks': [{'name': 'one', 'status': 'skipped', 'passed': True}]}):
                self.assertFalse(checks.verify_report({**value, **changes}))

    def test_runner_continues_after_failure_and_records_incomplete_http(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'build').mkdir()
            with patch.object(checks, 'ROOT', root), patch.object(checks, 'fingerprint', return_value='source'), \
                 patch.object(checks.shutil, 'which', return_value='synthetic'), \
                 patch.object(checks, 'run_step', side_effect=lambda name, *args: {'name': name, 'passed': False, 'status': 'failed'}) as run, \
                 patch.object(checks, 'smoke', side_effect=AssertionError('stale resources')), \
                 patch('sys.argv', ['check_local']), patch('builtins.print'):
                self.assertEqual(checks.main(), 1)
            self.assertEqual(run.call_count, 6)
            report = json.loads(next((root / 'build/local-check').glob('*/report.json')).read_text())
            self.assertEqual(report['status'], 'failed')
            self.assertEqual(report['checks'][-1]['status'], 'skipped')

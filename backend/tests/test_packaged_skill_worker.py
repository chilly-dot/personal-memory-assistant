"""Skill workers must execute scripts without starting a second application server."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

LAUNCHER = Path(__file__).resolve().parents[2] / 'packaging' / 'launcher.py'


class PackagedSkillWorkerTests(unittest.TestCase):
    def run_worker(self, body, arguments=(), sibling=None):
        with tempfile.TemporaryDirectory(prefix='pm-skill-worker-') as folder:
            root = Path(folder)
            script = root / 'worker.py'
            script.write_text(body, encoding='utf-8')
            if sibling:
                (root / 'helper.py').write_text(sibling, encoding='utf-8')
            logfile = root / 'worker.log'
            app_home = root / 'must-not-start-app'
            environment = {**os.environ, 'PM_APP_HOME': str(app_home), 'PYTHONUTF8': '1'}
            result = subprocess.run([sys.executable, str(LAUNCHER), '--run-skill-python', str(script),
                                     '--script-log', str(logfile), '--', *arguments], cwd=root,
                                    env=environment, capture_output=True, timeout=15)
            self.assertFalse(app_home.exists(), 'Script worker unexpectedly initialized app storage')
            return result.returncode, logfile.read_text(encoding='utf-8')

    def test_arguments_unicode_and_sibling_import(self):
        code, log = self.run_worker('import json,sys,helper\nprint(json.dumps([helper.MESSAGE,sys.argv[1:]],ensure_ascii=False))\n',
                                    ['--smoke-result', '合成 参数'], 'MESSAGE="合成模块"\n')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(log), ['合成模块', ['--smoke-result', '合成 参数']])

    def test_script_exit_code_is_preserved(self):
        code, log = self.run_worker('print("before exit")\nraise SystemExit(7)\n')
        self.assertEqual(code, 7)
        self.assertIn('before exit', log)

    def test_exception_is_logged_and_reported_as_failure(self):
        code, log = self.run_worker('raise RuntimeError("synthetic worker failure")\n')
        self.assertEqual(code, 1)
        self.assertIn('RuntimeError: synthetic worker failure', log)

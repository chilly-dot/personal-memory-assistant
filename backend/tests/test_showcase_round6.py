import json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from scripts.prepare_demo import ROOT,destination

class DemoTests(unittest.TestCase):
    def test_requires_new_isolated_build_directory(self):
        for path in (ROOT/'backend/data',ROOT/'build',ROOT.parent/'demo'):
            with self.assertRaises(ValueError):destination(path)
        with tempfile.TemporaryDirectory(dir=ROOT/'build') as folder:
            with self.assertRaises(ValueError):destination(folder)
            target=destination(Path(folder)/'new-demo');self.assertFalse(target.exists())

    def test_actual_offline_demo_has_labelled_data_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'build') as folder:
            target=Path(folder)/'demo';cmd=[sys.executable,str(ROOT/'scripts/prepare_demo.py'),'--data-dir',str(target)]
            first=subprocess.run(cmd,cwd=ROOT,env={**os.environ,'PYTHONIOENCODING':'utf-8'},capture_output=True,text=True,encoding='utf-8',timeout=120)
            self.assertEqual(first.returncode,0,first.stderr[-500:])
            marker=json.loads((target/'demo-manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(marker['paid_calls'],0);self.assertTrue(marker['synthetic_only']);self.assertEqual(marker['memory_count'],4)
            before=(target/'accounts.json').read_bytes()
            second=subprocess.run(cmd,cwd=ROOT,capture_output=True,timeout=30)
            self.assertNotEqual(second.returncode,0);self.assertEqual((target/'accounts.json').read_bytes(),before)

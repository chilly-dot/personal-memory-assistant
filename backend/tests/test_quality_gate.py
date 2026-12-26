import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from scripts import quality_gate as gate


class QualityGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name);(self.root/'build').mkdir();(self.root/'frontend').mkdir()
        self.source=self.root/'frontend/styles.css';self.source.write_text('initial')
        self.patches=[patch.object(gate,'ROOT',self.root),patch.object(gate,'OUT',self.root/'build/quality'),patch.object(gate,'REPORT',self.root/'build/quality/gate.json')]
        for p in self.patches:p.start()

    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()

    def test_failed_test_invalidates_previous_gate(self):
        gate.OUT.mkdir()
        gate.REPORT.write_text(json.dumps({'suite':'all','status':'passed','source_sha256':gate.fingerprint()}))
        with patch('sys.argv',['gate']),patch.object(gate.subprocess,'run',return_value=SimpleNamespace(returncode=1)),patch.object(gate.shutil,'which',return_value='synthetic-command'):
            with self.assertRaises(RuntimeError):gate.main()
        self.assertEqual(json.loads(gate.REPORT.read_text())['status'],'failed')
        with patch('sys.argv',['gate','--verify-existing']):
            with self.assertRaises(SystemExit):gate.main()

    def test_modified_source_invalidates_passing_gate(self):
        gate.OUT.mkdir()
        gate.REPORT.write_text(json.dumps({'suite':'all','status':'passed','source_sha256':gate.fingerprint()}))
        with patch('sys.argv',['gate','--verify-existing']):gate.main()
        self.source.write_text('changed')
        with patch('sys.argv',['gate','--verify-existing']):
            with self.assertRaises(SystemExit):gate.main()

    def test_partial_report_cannot_authorize_installer(self):
        gate.OUT.mkdir()
        for suite in gate.SUITES:
            gate.REPORT.write_text(json.dumps({'suite':suite,'status':'passed','source_sha256':gate.fingerprint()}))
            with self.subTest(suite=suite), patch('sys.argv',['gate','--verify-existing']):
                with self.assertRaises(SystemExit):gate.main()

    def test_missing_report_cannot_bypass_gate(self):
        with patch('sys.argv',['gate','--verify-existing']):
            with self.assertRaises(FileNotFoundError):gate.main()

    def test_changed_local_model_invalidates_passing_gate(self):
        model=self.root/'models/team-e5';model.mkdir(parents=True)
        (model/'model.onnx').write_bytes(b'synthetic initial model')
        gate.OUT.mkdir()
        gate.REPORT.write_text(json.dumps({'suite':'all','status':'passed','source_sha256':gate.fingerprint()}))
        (model/'model.onnx').write_bytes(b'synthetic changed model')
        with patch('sys.argv',['gate','--verify-existing']):
            with self.assertRaises(SystemExit):gate.main()

    def test_changed_portable_graph_invalidates_passing_gate(self):
        model=self.root/'models/team-e5';model.mkdir(parents=True)
        derived=model/'model-portable.onnx';derived.write_bytes(b'synthetic prepared graph')
        gate.OUT.mkdir()
        gate.REPORT.write_text(json.dumps({'suite':'all','status':'passed','source_sha256':gate.fingerprint()}))
        derived.write_bytes(b'changed graph')
        with patch('sys.argv',['gate','--verify-existing']):
            with self.assertRaises(SystemExit):gate.main()

    def test_changed_reranker_model_invalidates_passing_gate(self):
        model=self.root/'models/team-reranker';model.mkdir(parents=True)
        weight=model/'model.onnx';weight.write_bytes(b'synthetic pair model')
        gate.OUT.mkdir()
        gate.REPORT.write_text(json.dumps({'suite':'all','status':'passed','source_sha256':gate.fingerprint()}))
        weight.write_bytes(b'changed pair model')
        with patch('sys.argv',['gate','--verify-existing']):
            with self.assertRaises(SystemExit):gate.main()

import asyncio
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import httpx
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient
from fastapi import FastAPI, Request
from backend import diagnostics as d
from backend.runtime_paths import account_scope

A='a'*32
B='b'*32
SECRET='private-chat-credential@example.invalid'


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.scope=account_scope(A);self.scope.__enter__()
        self.root=patch.object(d,'ROOT_DATA_DIR',Path(self.tmp.name));self.root.start()

    def tearDown(self):
        self.root.stop();self.scope.__exit__(None,None,None);self.tmp.cleanup()

    def test_exception_never_exports_message_and_trace_is_correlated(self):
        token=d.trace_id.set('c'*32)
        try:
            with self.assertRaises(ValueError):
                with d.span('agent.tool',task_id='d'*32,tool='create_todo'):raise ValueError(SECRET)
        finally:d.trace_id.reset(token)
        data=d.snapshot();row=data['events'][0]
        self.assertNotIn(SECRET,json.dumps(data))
        self.assertEqual(row['trace_id'],'c'*32)
        self.assertEqual(row['error_code'],'VALIDATION_ERROR')
        self.assertEqual(row['task_id'],'d'*32)

    def test_account_isolation_and_unknown_fields(self):
        d.record('agent.tool',tool=SECRET,task_id=SECRET)
        with account_scope(B):self.assertEqual(d.snapshot()['events'],[])
        self.assertNotIn(SECRET,json.dumps(d.snapshot()))

    def test_bounded_rotation_and_export_zip(self):
        with patch.object(d,'MAX_BYTES',350):
            for _ in range(50):d.record('agent.tool')
        self.assertLessEqual(len(list(d._directory().glob('*.jsonl'))),3)
        with zipfile.ZipFile(io.BytesIO(d.export_zip())) as archive:
            self.assertEqual(set(archive.namelist()),{'diagnostics.json','README.txt'})
            self.assertEqual(json.loads(archive.read('diagnostics.json'))['scope'],'current_account')

    def test_disk_failure_does_not_break_business(self):
        with patch.object(Path,'mkdir',side_effect=OSError('disk full')):
            d.record('http.request')

    def test_cancelled_operation_is_not_reported_as_success(self):
        with self.assertRaises(asyncio.CancelledError):
            with d.span('agent.tool'):raise asyncio.CancelledError()
        self.assertEqual(d.snapshot()['events'][0]['status'],'cancelled')

    def test_failed_response_records_one_model_event(self):
        from backend.llm import transport
        async def run():
            with patch.object(transport,'_post_model_json',return_value=httpx.Response(429)):
                return await transport.post_model_json('https://unused.invalid',headers={'authorization':SECRET},json={'messages':SECRET},timeout=1)
        self.assertEqual(asyncio.run(run()).status_code,429)
        rows=d.snapshot()['events'];self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['status'],'error');self.assertNotIn(SECRET,json.dumps(rows))

    def test_request_template_header_error_and_no_sensitive_request_fields(self):
        async def route(request: Request):
            if request.path_params['identity']=='fail':raise RuntimeError(SECRET)
            return JSONResponse({'ok':True})
        app=FastAPI()
        app.add_api_route('/api/items/{identity}',route,methods=['GET','POST'])
        class Identity:
            def __init__(self,app):self.app=app
            async def __call__(self,scope,receive,send):
                scope['pm_account_id']=A
                with account_scope(A):await self.app(scope,receive,send)
        app.add_middleware(Identity)
        app.add_middleware(d.DiagnosticMiddleware)
        with TestClient(app) as client:
            good=client.post('/api/items/'+SECRET+'?key='+SECRET,json={'content':SECRET},headers={'x-request-id':SECRET})
            bad=client.get('/api/items/fail')
        self.assertRegex(good.headers['x-request-id'],r'^[a-f0-9]{32}$')
        self.assertEqual(bad.status_code,500)
        self.assertEqual(bad.json()['request_id'],bad.headers['x-request-id'])
        data=d.snapshot();self.assertNotIn(SECRET,json.dumps(data));self.assertNotIn(SECRET,bad.text)
        self.assertEqual(data['events'][0]['route'],'/api/items/{identity}')
        self.assertEqual(data['summary']['errors'],1)

    def test_diagnostics_endpoints_require_authentication(self):
        from backend.main import app
        with patch.object(app.state,'allow_legacy_test_access',False):
            with TestClient(app) as client:
                self.assertEqual(client.get('/api/diagnostics').status_code,401)
                self.assertEqual(client.get('/api/diagnostics/export').status_code,401)

    def test_authenticated_export_only_includes_current_account(self):
        from backend.main import app
        from backend import accounts
        d.record('agent.tool',tool='create_todo')
        with patch.object(accounts,'authenticated',return_value={'id':B}),TestClient(app) as client:
            self.assertEqual(client.get('/api/diagnostics').json()['events'],[])
        with patch.object(accounts,'authenticated',return_value={'id':A}),TestClient(app) as client:
            response=client.get('/api/diagnostics/export')
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['cache-control'],'no-store')
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                rows=json.loads(archive.read('diagnostics.json'))['events']
                self.assertEqual(len(rows),1)
                self.assertEqual(rows[0]['tool'],'create_todo')

    def test_background_task_and_ppt_stage_do_not_export_messages(self):
        from backend import job_agent
        from backend.pptgen import pipeline
        job_agent.event({'id':'e'*32,'status':'failed','events':[]},SECRET,SECRET)
        with patch.object(pipeline,'JOBS',{}):
            pipeline.set_stage('ppt-20261120-123456-abcd','render',80,SECRET)
            pipeline._fail('ppt-20261120-123456-abcd',SECRET)
        rows=d.snapshot()['events']
        self.assertEqual([r['operation'] for r in rows],['task.state','ppt.stage','ppt.stage'])
        self.assertEqual(rows[-1]['stage'],'failed')
        self.assertNotIn(SECRET,json.dumps(rows))

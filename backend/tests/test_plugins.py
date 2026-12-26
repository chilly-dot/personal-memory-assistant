"""End-to-end checks for the default (no grants) and explicit plugin states."""
import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from contextlib import ExitStack, nullcontext
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import plugins
from backend.main import app
from backend.runtime_paths import account_scope
from backend.conversation_agent import TOOLS


class PluginTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for mod in ('runtime_paths', 'accounts'):
            stack.enter_context(patch('backend.'+mod+'.ROOT_DATA_DIR', root))
        stack.enter_context(patch.object(app.state, 'allow_legacy_test_access', False))
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('view.html', '<section>Test</section>')
            z.writestr('frontend/diet.css', '/* isolated fixture */')
        self.package = archive.getvalue()
        meta = dict(plugins.CATALOG['diet'], size=len(self.package),
                    sha256=hashlib.sha256(self.package).hexdigest())
        stack.enter_context(patch.dict(plugins.CATALOG, diet=meta))
        self.client = stack.enter_context(TestClient(app))
        self.owner = self.register('PluginAlice')

    def register(self, username):
        res = self.client.post('/api/auth/register', json=dict(username=username, password='plugin-test-1234'))
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()['account']['id']

    def upload(self, body):
        return self.client.post('/api/plugins/import', files={'file':('example.pmplugin', body)})

    def test_compact_navigation_never_grants_access(self):
        route='/api/plugins/navigation/layout'
        start=self.client.get('/api/plugins').json()
        self.assertEqual(start['navigation'],{'classic':False,'pinned':[]})
        self.assertEqual(start['optional'],{'life':['ledger','diet'],'career':['career'],'ppt':['ppt']})
        self.assertEqual(len(plugins.BUILTINS),19)
        for pins in [['bad'],['diet'],['life','life'],['life','ppt','career','inbox']]:
            self.assertEqual(self.client.put(route,json={'pinned':pins}).status_code,422)
        self.grant(self.upload(self.package).json())
        self.client.put('/api/plugins/diet/sidebar',json={'hidden':True}).raise_for_status()
        before=self.client.get('/api/plugins').json()['plugins']
        layout={'classic':True,'pinned':['life','career']}
        self.client.put(route,json=layout).raise_for_status()
        after=self.client.get('/api/plugins').json()
        self.assertEqual(after['navigation'],layout)
        self.assertEqual(after['plugins'],before)
        self.assertEqual(self.client.get('/api/ledger').status_code,403)
        self.register('NavigationBob')
        self.assertEqual(self.client.get('/api/plugins').json()['navigation'],start['navigation'])

    def test_bundled_tool_requires_consent_and_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'backend/builtin_tools'
            root.mkdir(parents=True)
            archive=root/'quicknotes.pmplugin'
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr('view.html','<section>Quick notes fixture</section>')
            payload=archive.read_bytes()
            meta=dict(plugins.CATALOG['quicknotes'],size=len(payload),sha256=hashlib.sha256(payload).hexdigest())
            with patch.object(plugins,'BASE',Path(tmp)),patch.dict(plugins.CATALOG,quicknotes=meta),patch.object(plugins.httpx,'stream',side_effect=AssertionError):
                archive.write_bytes(payload[:-1])
                self.assertEqual(self.client.post('/api/plugins/quicknotes/install').status_code,400)
                archive.write_bytes(payload)
                tool=self.client.post('/api/plugins/quicknotes/install').json()
                self.assertEqual(tool['source'],'builtin')
                self.assertFalse(tool['enabled'])
                self.assertEqual(self.client.get('/api/quicknotes').status_code,403)
                self.grant(tool)
                self.assertEqual(self.client.get('/api/quicknotes').status_code,200)
                self.client.put('/api/plugins/quicknotes',json={'enabled':False}).raise_for_status()
                self.assertEqual(self.client.get('/api/quicknotes').status_code,403)

    def grant(self, p, agent=False):
        res = self.client.put('/api/plugins/'+p['id'], json=dict(enabled=True, agent=agent, permissions=p['permissions']))
        self.assertEqual(res.status_code, 200, res.text)

    def test_lifecycle_access_data_and_account_isolation(self):
        api = '/api/diet/foods'
        url = '/api/plugins/diet'
        def ai_visible():
            with account_scope(self.owner):
                return 'get_diet_summary' in {r['name'] for r in TOOLS.catalog()}
        self.assertFalse(any(p['installed'] for p in self.client.get('/api/plugins').json()['plugins']))
        self.assertEqual(self.client.get(api).status_code, 403)
        self.assertEqual(self.upload(self.package[:-1]).status_code, 400)
        p = self.upload(self.package).json()
        self.assertFalse(p['enabled'])
        self.assertEqual(self.client.put(url, json={'enabled':True}).status_code, 403)
        self.assertEqual(self.client.get('/static/diet.css').status_code, 403)
        self.grant(p)
        self.assertEqual(self.client.get('/static/diet.css').status_code, 200)
        self.assertFalse(ai_visible())
        self.grant(p, True)
        self.assertTrue(ai_visible())
        food = self.client.post(api, json={'name':'固定餐', 'basis':'serving', 'kcal':321}).json()
        self.assertEqual(self.client.put(url, json={'enabled':False}).status_code, 200)
        self.assertFalse(ai_visible())
        self.assertEqual(self.client.get(api).status_code, 403)
        self.client.delete(url).raise_for_status()
        self.assertFalse(plugins.package_root('diet').exists())
        self.grant(self.upload(self.package).json())
        self.assertIn(food['id'], self.client.get(api).text)
        self.register('PluginBob')
        self.assertEqual(self.client.get(api).status_code, 403)
        self.grant(self.upload(self.package).json())
        self.assertNotIn(food['id'], self.client.get(api).text)
        self.client.delete(url).raise_for_status()
        self.assertTrue(plugins.package_root('diet').exists())

    def test_replacing_core_tasks_preserves_dormant_jobs(self):
        from backend.agent_store import TaskStore
        with account_scope(self.owner):
            store = TaskStore()
            job = dict(id='a'*32, kind='career', created_at='2026-12-10')
            store.save(job)
            store.restore([], 'replace', preserve_career=True)
            self.assertEqual(store.get(job['id'])['kind'], 'career')

    def test_cloud_snapshot_rejects_executable_cache(self):
        from backend.cloud_snapshot import validate_name
        with self.assertRaises(ValueError):
            validate_name('data/plugin-packages/diet/abc/backend/api/diet.py')
        self.assertEqual(validate_name('data/profiles/me/plugins/installed.json'),
                         'data/profiles/me/plugins/installed.json')

    def test_checklist_cannot_supply_code(self):
        data = dict(id='ext-demo', version='1.0.0', name='Demo', description='Test', items=['one'])
        for invalid in (dict(data,script='bad'), dict(data,id='diet'), dict(data,items=['x','x'])):
            self.assertEqual(self.upload(json.dumps(invalid)).status_code, 400)
        p = self.upload(json.dumps(data)).json()
        self.grant(p, True)
        self.assertFalse(self.client.get('/api/plugins').json()['plugins'][-1]['agent'])
        url = '/api/plugins/ext-demo/checklist'
        self.client.put(url, json=dict(item='one',checked=True)).raise_for_status()
        self.assertEqual(self.client.get(url).json()['done'], ['one'])
        self.client.delete('/api/plugins/ext-demo').raise_for_status()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.grant(self.upload(json.dumps(data)).json())
        self.assertEqual(self.client.get(url).json()['done'], ['one'])

    def test_store_checks_download_before_install(self):
        origin = 'https://plugins.example.test/v1'
        with patch.dict(os.environ, PM_PLUGIN_STORE_URL=origin):
            for content, status in [(b'bad',400),(self.package,200)]:
                url = origin+'/diet.pmplugin'
                response = httpx.Response(200, content=content, request=httpx.Request('GET',url))
                with patch.object(plugins.httpx,'stream',return_value=nullcontext(response)) as stream:
                    result = self.client.post('/api/plugins/diet/install')
                    self.assertEqual(result.status_code, status, result.text)
                    stream.assert_called_once_with('GET',url,follow_redirects=False,timeout=60)

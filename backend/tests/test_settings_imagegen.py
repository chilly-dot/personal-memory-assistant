import base64
import copy
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from backend.config import config
from backend.main import app
app.state.allow_legacy_test_access = True


class ImageGenerationConnectionTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {'base_url': 'https://mock/v1', 'api_key': 'private-test-key', 'model': 'saved-model', 'size': '512x512'}
        stream = io.BytesIO(); Image.new('RGB', (512, 512), 'white').save(stream, 'PNG')
        self.png = stream.getvalue()
        self.calls = []

    def request(self, handler, body=None, cfg=None):
        original = httpx.AsyncClient
        def transport(request):
            self.calls.append(request)
            return handler(request)
        with patch.object(config, 'get_image_gen_cfg', return_value=self.cfg if cfg is None else cfg), \
             patch('backend.pptgen.illustrations.httpx.AsyncClient', side_effect=lambda **kw: original(transport=httpx.MockTransport(transport), **kw)):
            return TestClient(app).post('/api/settings/test_image_gen', json=body)

    def encoded(self):
        return httpx.Response(200, json={'data': [{'b64_json': base64.b64encode(self.png).decode()}]})

    def test_form_values_reuse_saved_key_without_saving_and_clean_temp_files(self):
        before = copy.deepcopy(self.cfg)
        original_save = Image.Image.save
        outputs = []
        def save(image, fp, *args, **kwargs):
            if isinstance(fp, Path): outputs.append(fp)
            return original_save(image, fp, *args, **kwargs)
        with patch.object(Image.Image, 'save', save), patch.object(config, 'update') as update:
            response = self.request(lambda req: self.encoded(), {'model': 'form-model', 'api_key': '', 'size': '1024x1024', 'base_url': 'https://form/v1/'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['width'], 512)
        body = json.loads(self.calls[0].content)
        self.assertEqual(body['model'], 'form-model'); self.assertEqual(body['n'], 1); self.assertEqual(body['size'], '1024x1024')
        self.assertEqual(str(self.calls[0].url), 'https://form/v1/images/generations')
        self.assertEqual(self.calls[0].headers['authorization'], 'Bearer private-test-key')
        self.assertNotIn('private-test-key', response.text)
        self.assertEqual(self.cfg, before); update.assert_not_called()
        self.assertTrue(outputs); self.assertTrue(all(not path.exists() for path in outputs))

    def test_url_response_is_downloaded_and_validated(self):
        response = self.request(lambda req: httpx.Response(200, json={'data': [{'url': 'https://images.example/test.png'}]}) if req.method == 'POST' else httpx.Response(200, content=self.png))
        self.assertEqual(response.status_code, 200); self.assertEqual(len(self.calls), 2)
        self.assertNotIn('authorization', self.calls[1].headers)

    def test_missing_fields_and_invalid_address_do_not_call_provider(self):
        response = self.request(lambda req: self.encoded(), cfg={})
        self.assertEqual(response.status_code, 400)
        for address in ('not-a-url', 'file:///tmp/test', 'http://['):
            response = self.request(lambda req: self.encoded(), {'base_url': address})
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.calls, [])

    def test_provider_failures_are_actionable_and_do_not_leak_response_or_key(self):
        for status, token in ((400,'尺寸'), (401,'Key'), (403,'权限'), (404,'地址'), (429,'配额'), (503,'稍后')):
            response = self.request(lambda req: httpx.Response(status, text='private-test-key provider-error-secret'))
            self.assertEqual(response.status_code, 502); self.assertIn(token, response.json()['detail'])
            self.assertNotIn('private-test-key', response.text); self.assertNotIn('provider-error-secret', response.text)

    def test_invalid_payload_and_non_image_are_rejected(self):
        bodies = ({'data': []}, {'data': ['bad']}, [], {'data': [{'b64_json': '!!!'}]}, {'data': [{'b64_json': base64.b64encode(b'not an image').decode()}]})
        for body in bodies:
            response = self.request(lambda req: httpx.Response(200, json=body))
            self.assertEqual(response.status_code, 502)
        response = self.request(lambda req: httpx.Response(200, text='<html>not a model API</html>'))
        self.assertEqual(response.status_code, 502); self.assertIn('JSON', response.json()['detail'])

    def test_timeout_is_reported_without_automatic_retry(self):
        def handle(request): raise httpx.ReadTimeout('private-test-key', request=request)
        response = self.request(handle)
        self.assertEqual(response.status_code, 502); self.assertIn('超时', response.json()['detail'])
        self.assertEqual(len(self.calls), 1); self.assertNotIn('private-test-key', response.text)

    def test_image_download_failure_is_distinguished(self):
        response = self.request(lambda req: httpx.Response(200, json={'data': [{'url': 'https://images.example/fail.png'}]}) if req.method == 'POST' else httpx.Response(403))
        self.assertEqual(response.status_code, 502); self.assertIn('下载失败', response.json()['detail'])

    def test_seedream_legacy_form_is_adapted_without_saving(self):
        cfg = {'base_url': 'https://ark.cn-beijing.volces.com/api/v3/images/generations/',
               'model': 'Doubao-Seedream-5.0-lite', 'size': '1536x1024', 'api_key': 'private-test-key'}
        before = copy.deepcopy(cfg)
        with patch.object(config, 'update') as update:
            response = self.request(lambda req: self.encoded(), cfg=cfg)
        self.assertEqual(response.status_code, 200)
        body = json.loads(self.calls[0].content)
        self.assertEqual(body['model'], 'doubao-seedream-5-0-260128')
        self.assertEqual(body['size'], '2K')
        self.assertEqual(str(self.calls[0].url), 'https://ark.cn-beijing.volces.com/api/v3/images/generations')
        self.assertEqual(response.json()['effective_config']['size'], '2K')
        self.assertIn('参数适配', response.json()['note'])
        self.assertNotIn('private-test-key', response.text)
        update.assert_not_called(); self.assertEqual(cfg, before); self.assertEqual(len(self.calls), 1)

    def test_seedream_invalid_custom_sizes_are_rejected_without_a_paid_call(self):
        for size in ('512x512', '1K', '4096x4097', '0x2048', '100000x40', 'not-a-size'):
            response = self.request(lambda req: self.encoded(), {
                'base_url': 'https://ark.cn-beijing.volces.com/api/v3',
                'model': 'doubao-seedream-5-0-260128', 'size': size})
            self.assertEqual(response.status_code, 400)
            self.assertIn('2K', response.json()['detail'])
        self.assertEqual(self.calls, [])

    def test_seedream_preserves_supported_custom_sizes_and_versioned_models(self):
        for size, expected in [('2k', '2K'), ('3K', '3K'), ('4K', '4K'), ('2560X1440', '2560x1440'), ('4096x4096', '4096x4096')]:
            response = self.request(lambda req: self.encoded(), {
                'base_url': 'https://ark.cn-beijing.volces.com/api/v3',
                'model': 'doubao-seedream-5-0-lite-260128', 'size': size})
            self.assertEqual(response.status_code, 200)
            body = json.loads(self.calls[-1].content)
            self.assertEqual(body['model'], 'doubao-seedream-5-0-lite-260128')
            self.assertEqual(body['size'], expected)

    def test_full_endpoint_for_other_providers_is_not_duplicated(self):
        response = self.request(lambda req: self.encoded(), {'base_url': 'https://mock/v1/images/generations/'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(str(self.calls[0].url), 'https://mock/v1/images/generations')
        self.assertEqual(json.loads(self.calls[0].content)['size'], '512x512')

    def test_seedream_alias_on_other_provider_is_not_rewritten(self):
        response = self.request(lambda req: self.encoded(), {'model': 'Doubao-Seedream-5.0-lite', 'size': '1536x1024'})
        self.assertEqual(response.status_code, 200)
        body = json.loads(self.calls[0].content)
        self.assertEqual(body['model'], 'Doubao-Seedream-5.0-lite'); self.assertEqual(body['size'], '1536x1024')

    def test_formal_generation_uses_the_same_seedream_adaptation(self):
        import asyncio
        import tempfile
        from backend.pptgen.illustrations import generate_illustration
        original = httpx.AsyncClient
        def handle(request):
            self.calls.append(request)
            return self.encoded()
        cfg = {'base_url': 'https://ark.cn-beijing.volces.com/api/v3/images/generations',
               'model': 'Doubao-Seedream-5.0-lite', 'size': '1536x1024', 'api_key': 'private-test-key'}
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(config, 'get_image_gen_cfg', return_value=cfg), \
             patch('backend.pptgen.illustrations.httpx.AsyncClient', side_effect=lambda **kw: original(transport=httpx.MockTransport(handle), **kw)):
            filename = asyncio.run(generate_illustration(Path(folder), 1, 'A circle', 'Test'))
            self.assertTrue((Path(folder) / 'assets' / filename).exists())
        self.assertEqual(json.loads(self.calls[0].content)['size'], '2K')
        self.assertEqual(json.loads(self.calls[0].content)['model'], 'doubao-seedream-5-0-260128')

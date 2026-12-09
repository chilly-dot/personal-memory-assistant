"""OCR uses real configuration/accounting with synthetic images and a mocked provider."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from PIL import Image

from backend import ai_governance as gov, ocr
from backend.config import config
from backend.llm import transport
from backend.runtime_paths import account_scope


class OCRTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = patch('backend.runtime_paths.ROOT_DATA_DIR', Path(self.temp.name))
        self.root.start()
        self.addCleanup(self.root.stop)
        self.scope = account_scope('ocr-' + uuid4().hex)
        self.scope.__enter__()
        self.addCleanup(self.scope.__exit__, None, None, None)
        config.update({
            'llm': {'base_url': 'https://text.example/v1', 'api_key': 'synthetic-text', 'model': 'text'},
            'embedding': {'base_url': 'https://embed.example/v1', 'api_key': 'synthetic-embed'},
            'vision': {'base_url': '', 'api_key': '', 'model': 'vision', 'use_llm_credentials': True},
        })
        self.stream = io.BytesIO()
        Image.new('RGB', (16, 16), 'white').save(self.stream, format='PNG')
        self.image = self.stream.getvalue()

    def response(self, *, usage=True):
        body = {'choices': [{'message': {'content': json.dumps({
            'title': '合成证书', 'category': 'honor', 'text': '仅供测试', 'tags': ['合成'],
        }, ensure_ascii=False)}}]}
        if usage:
            body['usage'] = {'prompt_tokens': 100, 'completion_tokens': 20, 'total_tokens': 120}
        return httpx.Response(200, json=body, request=httpx.Request('POST', 'https://text.example/v1/chat/completions'))

    async def test_reused_text_credentials_reach_provider_and_usage_ledger(self):
        with patch.object(transport, '_post_model_json', AsyncMock(return_value=self.response())) as network:
            result = await ocr.ocr_image(self.image)
        self.assertEqual(result['title'], '合成证书')
        self.assertEqual(network.call_args.args[0], 'https://text.example/v1/chat/completions')
        self.assertEqual(network.call_args.kwargs['headers']['authorization'], 'Bearer synthetic-text')
        self.assertEqual(network.call_args.kwargs['json']['model'], 'vision')
        summary = gov.summary()
        self.assertEqual(summary['requests'], 1)
        self.assertEqual(summary['tokens'], 120)
        self.assertEqual(summary['groups'][0]['provider_usage'], 1)
        ledger = next(Path(self.temp.name).rglob('ai-usage.sqlite3')).read_bytes()
        self.assertNotIn(b'synthetic-text', ledger)
        self.assertNotIn(b'data:image', ledger)

    def test_explicit_vision_settings_win(self):
        config.update({'vision': {'use_llm_credentials': False, 'base_url': 'https://vision.example/v1', 'api_key': 'synthetic-vision'}})
        self.assertEqual(ocr._vision_cfg()['api_key'], 'synthetic-vision')

    def test_legacy_embedding_credentials_are_still_supported(self):
        config.update({'vision': {'use_llm_credentials': False, 'model': ''}})
        cfg = ocr._vision_cfg()
        self.assertEqual(cfg['base_url'], 'https://embed.example/v1')
        self.assertEqual(cfg['api_key'], 'synthetic-embed')
        self.assertEqual(cfg['model'], ocr.DEFAULT_VL_MODEL)

    async def test_partial_explicit_settings_never_mix_provider_credentials(self):
        config.update({'vision': {'use_llm_credentials': False, 'base_url': 'https://vision.example/v1'}})
        with patch.object(transport, '_post_model_json', AsyncMock()) as network:
            self.assertIsNone(await ocr.ocr_image(self.image))
        network.assert_not_called()

    async def test_reuse_with_missing_text_credentials_never_falls_back_to_embedding(self):
        config.update({'llm': {'api_key': ''}})
        with patch.object(transport, '_post_model_json', AsyncMock()) as network:
            self.assertIsNone(await ocr.ocr_image(self.image))
        network.assert_not_called()

    async def test_jpeg_payload_has_correct_media_type(self):
        stream = io.BytesIO()
        Image.new('RGB', (16, 16), 'white').save(stream, format='JPEG')
        with patch.object(transport, '_post_model_json', AsyncMock(return_value=self.response())) as network:
            await ocr.ocr_image(stream.getvalue())
        content = network.call_args.kwargs['json']['messages'][0]['content']
        self.assertTrue(content[0]['image_url']['url'].startswith('data:image/jpeg;base64,'))

    async def test_deepseek_extraction_disables_thinking(self):
        config.update({'vision': {'model': 'deepseek-flash'}})
        with patch.object(transport, '_post_model_json', AsyncMock(return_value=self.response())) as network:
            await ocr.ocr_image(self.image)
        self.assertEqual(network.call_args.kwargs['json']['thinking'], {'type': 'disabled'})

    async def test_invalid_image_does_not_call_provider(self):
        with patch.object(transport, '_post_model_json', AsyncMock()) as network:
            self.assertIsNone(await ocr.ocr_image(b'not an image'))
        network.assert_not_called()

    async def test_request_budget_blocks_second_call_before_network(self):
        config.update({'ai_controls': {'max_requests': 1}})
        with gov.task_scope({'id': 'synthetic-ocr-budget'}), patch.object(
                transport, '_post_model_json', AsyncMock(return_value=self.response())) as network:
            await ocr.ocr_image(self.image)
            with self.assertRaises(gov.BudgetExceeded):
                await ocr.ocr_image(self.image)
        self.assertEqual(network.await_count, 1)

    async def test_unknown_image_cost_blocks_before_network_when_cost_budget_enabled(self):
        config.update({'ai_controls': {'max_cost': 1, 'input_price': 1, 'output_price': 1}})
        with gov.task_scope({'id': 'synthetic-ocr-cost'}), patch.object(transport, '_post_model_json', AsyncMock()) as network:
            with self.assertRaises(gov.BudgetExceeded):
                await ocr.ocr_image(self.image)
        network.assert_not_called()

    async def test_timeout_is_recorded_without_retry_or_private_log_output(self):
        with patch.object(transport, '_post_model_json', AsyncMock(side_effect=httpx.ReadTimeout('synthetic-private-key'))) as network:
            with self.assertLogs('backend.ocr', level='WARNING') as logs:
                self.assertIsNone(await ocr.ocr_image(self.image))
        self.assertEqual(network.await_count, 1)
        self.assertNotIn('synthetic-private-key', str(logs.output))
        self.assertEqual(gov.summary()['groups'][0]['uncertain'], 1)

    async def test_missing_usage_stays_unpriced(self):
        with patch.object(transport, '_post_model_json', AsyncMock(return_value=self.response(usage=False))):
            await ocr.ocr_image(self.image)
        summary = gov.summary()['groups'][0]
        self.assertEqual(summary['unpriced'], 1)
        self.assertEqual(summary['provider_usage'], 0)

    async def test_malformed_model_output_falls_back_but_keeps_usage(self):
        response = self.response()
        response = httpx.Response(200, json={'choices': []}, request=response.request)
        with patch.object(transport, '_post_model_json', AsyncMock(return_value=response)):
            self.assertIsNone(await ocr.ocr_image(self.image))
        self.assertEqual(gov.summary()['requests'], 1)

    async def test_import_preserves_original_and_stops_model_fallback_on_budget_error(self):
        from fastapi import UploadFile
        from backend.api import importer, attachments
        config.update({'ai_controls': {'max_cost': 1, 'input_price': 1, 'output_price': 1}})
        with patch.object(transport, '_post_model_json', AsyncMock()) as network, patch.object(
                importer.llm_client, 'chat', AsyncMock(side_effect=AssertionError('must not fall back to another model'))):
            result = await importer.import_files([UploadFile(filename='合成证书.png', file=io.BytesIO(self.image))])
        self.assertEqual(result['count'], 1)
        self.assertTrue(result['warnings'])
        file_id = result['drafts'][0]['attachments'][0]['file_id']
        self.assertEqual(attachments.find_file(file_id).read_bytes(), self.image)
        self.assertIn('存档文件', result['drafts'][0]['text'])
        network.assert_not_called()

    async def test_import_batch_shares_request_quota(self):
        from fastapi import UploadFile
        from backend.api import importer
        config.update({'ai_controls': {'max_requests': 1}})
        files = [UploadFile(filename=f'合成{i}.png', file=io.BytesIO(self.image)) for i in range(2)]
        with patch.object(transport, '_post_model_json', AsyncMock(return_value=self.response())) as network:
            result = await importer.import_files(files)
        self.assertEqual(network.await_count, 1)
        self.assertEqual(result['count'], 2)
        self.assertTrue(result['warnings'])

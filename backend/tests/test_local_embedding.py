import unittest
from unittest.mock import AsyncMock, patch
from backend import local_embedding as local
from backend.llm.client import OpenAICompatClient, embedding_space


class LocalEmbeddingTests(unittest.IsolatedAsyncioTestCase):
    async def test_preparation_endpoint_checks_files_without_loading_or_network(self):
        from backend.api.settings import local_embedding_preparation
        with patch.object(local.model,'available',return_value=False),patch.object(local,'embed',AsyncMock(side_effect=AssertionError('inference'))),patch.object(local.model,'encoder',side_effect=AssertionError('loaded')):
            result=await local_embedding_preparation()
            self.assertFalse(result['ready']);self.assertEqual(result['paid_calls'],0)
        with patch.object(local.model,'available',return_value=True):
            self.assertTrue((await local_embedding_preparation())['ready'])

    async def test_local_provider_requires_no_credentials_and_never_calls_remote_transport(self):
        client = OpenAICompatClient()
        with patch.object(client, '_embed_cfg', return_value={'provider': local.PROVIDER}), \
             patch.object(local, 'embed', AsyncMock(return_value=([1., 0.], 2))) as encode, \
             patch('backend.llm.client.post_model_json', AsyncMock(side_effect=AssertionError('remote call'))):
            self.assertEqual(await client.embed('合成查询', purpose='query'), ([1., 0.], 2))
            encode.assert_awaited_once_with('合成查询', 'query')

    async def test_missing_local_model_falls_back_without_remote_call(self):
        client = OpenAICompatClient()
        with patch.object(client, '_embed_cfg', return_value={'provider': local.PROVIDER}), \
             patch.object(local.model, 'available', return_value=False), \
             patch('backend.llm.client.post_model_json', AsyncMock()) as remote:
            self.assertEqual(await client.embed('合成资料'), (None, 0))
            remote.assert_not_called()

    def test_local_identity_does_not_depend_on_remote_credentials(self):
        self.assertEqual(embedding_space({'provider': local.PROVIDER}), embedding_space({
            'provider': local.PROVIDER, 'base_url': 'https://unused.example', 'api_key': 'unused', 'model': 'unused'}))
        self.assertNotEqual(embedding_space({}), embedding_space({'provider': local.PROVIDER}))

    def test_invalid_local_inputs_are_rejected_before_model_loading(self):
        with patch.object(local.model, 'encoder', side_effect=AssertionError('loaded')):
            for text, purpose in (('', 'query'), ('text', 'invalid'), ('x' * (local.MAX_CHARS + 1), 'passage')):
                with self.assertRaises(ValueError): local.encode(text, purpose)

    async def test_ocr_does_not_reuse_retained_remote_key_in_local_embedding_mode(self):
        from backend import ocr
        with patch.object(ocr.config, 'get_vision_cfg', return_value={}), \
             patch.object(ocr.config, 'get_embed_cfg', return_value={
                 'provider': local.PROVIDER, 'base_url': 'https://old.example', 'api_key': 'old-key'}):
            self.assertEqual(ocr._vision_cfg()['api_key'], '')

    async def test_api_probe_requires_available_model_and_sanitizes_inference_failure(self):
        from fastapi import HTTPException
        from backend.api.settings import test_embed, TestConfigRequest
        request = TestConfigRequest(provider=local.PROVIDER)
        with patch.object(local, 'status', return_value={'ready': False}):
            with self.assertRaises(HTTPException) as error: await test_embed(request)
            self.assertEqual(error.exception.status_code, 409)
        with patch.object(local, 'status', return_value={'ready': True}), \
             patch.object(local, 'embed', AsyncMock(side_effect=ValueError('private-path-and-secret'))):
            with self.assertRaises(HTTPException) as error: await test_embed(request)
            self.assertEqual(error.exception.status_code, 502)
            self.assertNotIn('private-path', error.exception.detail)
        with patch.object(local, 'status', return_value={'ready': True}), \
             patch.object(local, 'embed', AsyncMock(return_value=([1., 0.], 2))):
            self.assertEqual((await test_embed(request))['dimension'], 2)

    def test_query_prefix_and_passage_pooling_use_different_encodings(self):
        from threading import RLock
        from types import SimpleNamespace
        import numpy as np
        encode = unittest.mock.Mock(side_effect=[np.array([[1., 0.]]), np.array([[1., 0.], [0., 1.]])])
        encoder = SimpleNamespace(lock=RLock(), np=np, encode=encode,
            _prepare=unittest.mock.Mock(return_value=([], ['passage: first', 'passage: last'])))
        with patch.object(local.model, 'available', return_value=True), patch.object(local.model, 'encoder', return_value=encoder):
            self.assertEqual(local.encode('question', 'query'), ([1., 0.], 2))
            vector, dimension = local.encode('long source', 'passage')
        self.assertEqual(encode.call_args_list[0].args[0], ['query: question'])
        self.assertEqual(encode.call_args_list[1].args[0], ['passage: first', 'passage: last'])
        self.assertAlmostEqual(sum(value ** 2 for value in vector), 1., places=6)
        self.assertEqual(dimension, 2)


class LocalLifecycleTests(unittest.IsolatedAsyncioTestCase):
    # Reuse the account-scoped fixtures without duplicating the inherited tests.
    from backend.tests.test_retrieval_round2 import RetrievalRound2Tests as _fixtures
    setUp = _fixtures.setUp

    async def test_local_query_is_not_blocked_by_remote_cosine_cutoff(self):
        from backend.memory.semantic import SemanticMemory
        from backend.tests.test_retrieval_round2 import memory
        self.cfg['provider'] = local.PROVIDER
        store = SemanticMemory()
        item = await store.write(memory('本人负责温室湿度传感器校准。'))
        self.embed.return_value = ([.6, .8], 2)
        result = await store.read('What equipment did I calibrate?')
        self.assertIn(item.id, [row.id for row in result])
        self.embed.assert_awaited_with('What equipment did I calibrate?', purpose='query')

    async def test_missing_local_model_status_and_reindex_preserve_source(self):
        from backend.memory.semantic import SemanticMemory
        from backend.tests.test_retrieval_round2 import memory
        store = SemanticMemory()
        item = await store.write(memory('本地模型未准备时原记录仍然保留。'))
        self.cfg['provider'] = local.PROVIDER
        with patch.object(local, 'status', return_value={'ready': False}):
            self.assertFalse(store.retrieval_status()['configured'])
            with self.assertRaises(ValueError): await store.reindex()
        self.assertEqual(store._items[0].text, item.text)

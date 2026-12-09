"""Account-local vector lifecycle and retrieval coverage; no real model calls."""
import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from backend import conversation_agent as agent
from backend.config import config
from backend.memory.schema import MemoryItem
from backend.memory.semantic import SemanticMemory
from backend.memory.retrieval_index import eligible
from backend.persistence.vector_store import VectorStore, vector_store
from backend.runtime_paths import account_scope
from backend.tests import test_conversation_agent as fixtures
from backend.tests import test_accounts as account_fixtures


def memory(text, **kwargs):
    return MemoryItem(memory_type='semantic', storage_tier='long', text=text, **kwargs)


class RetrievalRound2Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = patch('backend.runtime_paths.ROOT_DATA_DIR', Path(self.temp.name))
        self.root.start(); self.addCleanup(self.root.stop)
        self.scope = account_scope('retrieval-round2-' + uuid4().hex)
        self.scope.__enter__(); self.addCleanup(self.scope.__exit__, None, None, None)
        self.cfg = {'base_url': 'https://embed-a.example/v1', 'model': 'model-a', 'api_key': 'synthetic-only'}
        self.cfg_patch = patch.object(config, 'get_embed_cfg', side_effect=lambda: dict(self.cfg))
        self.cfg_patch.start(); self.addCleanup(self.cfg_patch.stop)
        self.model = patch.object(agent.llm_client, 'embed', AsyncMock(return_value=([1., 0.], 2)))
        self.embed = self.model.start(); self.addCleanup(self.model.stop)

    async def test_switching_same_dimension_model_does_not_mix_old_vectors(self):
        store = SemanticMemory()
        old = await store.write(memory('海底观测使用声学传感器。'))
        self.cfg['model'] = 'model-b'
        new = await store.write(memory('机场客流使用红外计数器。'))
        self.assertIsNone(old.vector_id)
        self.assertEqual(vector_store.index['ids'], [new.id])

    async def test_provider_switch_uses_lexical_only_until_new_vectors_exist(self):
        store = SemanticMemory()
        await store.write(memory('海底观测使用声学传感器。'))
        self.cfg['base_url'] = 'https://embed-b.example/v1'
        with patch.object(vector_store, 'search', side_effect=AssertionError('incompatible vector space')):
            self.assertTrue(await store.read('海底观测'))

    async def test_duplicate_detection_never_uses_another_models_vectors(self):
        store = SemanticMemory()
        await store.write(memory('深海水听器检测声波。', category='project'))
        self.cfg['model'] = 'model-b'
        self.assertIsNone(await store._semantic_duplicate('project', '机场红外计数方案'))

    async def test_duplicate_detection_excludes_superseded_vector_rows(self):
        store = SemanticMemory()
        item = await store.write(memory('深海水听器检测声波。', category='project'))
        self.embed.return_value = ([0., 1.], 2)
        await store.update(item.id, {'text': '机场红外计数方案。'})
        self.embed.return_value = ([1., 0.], 2)
        self.assertIsNone(await store._semantic_duplicate('project', '深海水听器方案'))

    async def test_successful_repeated_query_reuses_embedding_but_model_switch_does_not(self):
        store = SemanticMemory()
        await store.write(memory('海底观测使用声学传感器。'))
        self.embed.reset_mock()
        await store.read('海底观测', 1)
        await store.read('海底观测', 5)
        self.assertEqual(self.embed.await_count, 1)
        self.cfg['model'] = 'model-b'
        await store.read('海底观测', 1)
        self.assertEqual(self.embed.await_count, 2)

    async def test_inflight_configuration_change_never_labels_old_vector_as_new_model(self):
        store = SemanticMemory()
        async def change_model(text):
            self.cfg['model'] = 'model-b'
            return [1., 0.], 2
        self.embed.side_effect = change_model
        item = await store.write(memory('海底观测使用声学传感器。'))
        self.assertIsNone(item.vector_id)
        self.assertIsNone(vector_store.vectors)

    async def test_pagination_reaches_more_than_twelve_non_category_matches(self):
        self.embed.return_value = (None, 0)
        from backend.memory import semantic_memory
        for index in range(25):
            await semantic_memory.write(memory('灯塔传感器校验批次记录。', id=f'{index:032x}'))
        row = fixtures.task()
        first = await agent.execute(row, 'search_memory', {'query': '灯塔传感器', 'offset': 0, 'limit': 10})
        second = await agent.execute(row, 'search_memory', {'query': '灯塔传感器', 'offset': 10, 'limit': 10})
        third = await agent.execute(row, 'search_memory', {'query': '灯塔传感器', 'offset': 20, 'limit': 10})
        self.assertEqual([len(page['items']) for page in (first, second, third)], [10, 10, 5])
        self.assertEqual(first['total_candidates'], 25)
        self.assertTrue(all(item['source_id'] == item['id'] for item in first['items']))
        from backend.ai_quality import finish_check
        quality = finish_check(row, [first['items'][0]['source_id']], message='按已读取的记录回答。')
        self.assertEqual(quality['valid_citations'], 1)
        self.assertFalse(third['has_more'])
        self.assertEqual(len({item['id'] for page in (first, second, third) for item in page['items']}), 25)

    async def test_aggregate_aliases_include_whole_categories_without_erasing_named_subject(self):
        from backend.memory.retriever import recall_semantic
        self.embed.return_value = (None, 0)
        store = SemanticMemory()
        info = []
        for text in ('本科就读海风大学。', '联系邮箱为 synthetic@example.invalid。', '籍贯西宁。', '2024年入学天河研究所。'):
            info.append(await store.write(memory(text, category='info')))
        skills = []
        for text in ('熟悉Rust编译工具。', '取得一级建造师执业资格。'):
            skills.append(await store.write(memory(text, category='skill')))
        async def recall(query):
            return await recall_semantic(store, query, top_k=2, complete_categories=True, category_query=query)
        rows = await recall('汇总我的个人信息和教育背景')
        self.assertEqual({item.id for item in rows}, {item.id for item in info})
        rows = await recall('汇总我的技能与证书')
        self.assertEqual({item.id for item in rows}, {item.id for item in skills})
        rows = await recall('汇总海风大学教育背景')
        self.assertEqual([item.id for item in rows], [info[0].id])
        self.assertEqual(await recall('汇总电工技能和证书'), [])

    def test_iso_as_of_date_respects_validity_interval(self):
        old = memory('2023年选择纸质通知。', event_time='2023-06-01',
                     metadata={'valid_from': '2023-06-01', 'valid_to': '2025-02-01'})
        self.assertTrue(eligible(old, '截至2025-01-15我的通知偏好？'))
        self.assertFalse(eligible(old, '截至2025-03-15我的通知偏好？'))

    def test_invalid_vector_cannot_poison_persisted_index(self):
        store = VectorStore()
        store.add('valid', [1., 0.], dimension=2)
        before = store.export_cache()
        for value, dimension in (([float('nan'), 0.], 2), ([0., 0.], 2), ([1., 0.], 3)):
            with self.subTest(value=value, dimension=dimension):
                with self.assertRaises(ValueError): store.add('invalid', value, dimension=dimension)
                self.assertEqual(store.export_cache(), before)

    def test_unlabelled_append_cannot_inherit_a_trusted_space(self):
        from backend.llm.client import embedding_space
        store = VectorStore()
        space = embedding_space()
        store.add('trusted', [1., 0.], space=space)
        store.add('unknown', [0., 1.])
        self.assertFalse(store.compatible(space))

    async def test_connection_probe_rejects_invalid_vectors_and_redacts_provider_errors(self):
        import httpx
        from fastapi import HTTPException
        from backend.api import settings
        request = settings.TestConfigRequest(**self.cfg)
        for response in (httpx.Response(200, json={'data': [{'embedding': [0, 0]}]}),
                         httpx.Response(401, text='synthetic-private-key provider-private-message')):
            with patch.object(settings, 'post_model_json', AsyncMock(return_value=response)):
                with self.assertRaises(HTTPException) as error:
                    await settings.test_embed(request)
                self.assertEqual(error.exception.status_code, 502)
                self.assertNotIn('synthetic-private', error.exception.detail)

    async def test_legacy_unknown_vectors_are_rebuilt_without_editing_source(self):
        self.embed.return_value = (None, 0)
        store = SemanticMemory()
        item = await store.write(memory('海底观测使用声学传感器。'))
        item.vector_id = vector_store.add(item.id, [0., 1.], dimension=2)
        store._persist()
        before = item.model_dump()
        self.assertEqual(store.retrieval_status()['pending'], 1)
        self.embed.return_value = ([1., 0.], 2)
        result = await store.reindex(10)
        self.assertEqual(result['completed'], 1)
        self.assertEqual(result['status']['pending'], 0)
        self.assertEqual(store._items[0].text, before['text'])
        self.assertEqual(store._items[0].updated_at, before['updated_at'])
        vector_store._load()
        self.assertEqual(SemanticMemory().retrieval_status()['indexed'], 1)

    async def test_reindex_limit_and_failure_preserve_remaining_memories(self):
        self.embed.return_value = (None, 0)
        store = SemanticMemory()
        for index in range(4): await store.write(memory(f'合成传感器记录{index}。'))
        self.embed.return_value = ([1., 0.], 2)
        self.embed.reset_mock()
        self.assertEqual((await store.reindex(2))['completed'], 2)
        self.assertEqual(self.embed.await_count, 2)
        self.embed.return_value = (None, 0)
        self.embed.reset_mock()
        result = await store.reindex(10)
        self.assertEqual(result['stopped'], 'embedding_unavailable_or_budget')
        self.assertEqual(result['status']['pending'], 2)
        self.assertEqual(self.embed.await_count, 1)
        self.assertEqual(len(SemanticMemory()._items), 4)

    async def test_reindex_skips_record_edited_while_embedding_is_pending(self):
        self.embed.return_value = (None, 0)
        store = SemanticMemory()
        item = await store.write(memory('原始合成记录。'))
        async def edit(text):
            store._items[0] = item.model_copy(update={'text': '用户已修改记录。'})
            store._persist()
            return [1., 0.], 2
        self.embed.side_effect = edit
        result = await store.reindex(10)
        self.assertEqual(result['completed'], 0)
        self.assertEqual(result['skipped'], 1)
        self.assertEqual(store._items[0].text, '用户已修改记录。')

    async def test_reindex_rolls_back_vector_and_reference_on_storage_failure(self):
        self.embed.return_value = (None, 0)
        store = SemanticMemory()
        await store.write(memory('原始合成记录。'))
        self.embed.return_value = ([1., 0.], 2)
        from backend.persistence.jsonl_store import JsonlStore
        before = vector_store.export_cache()
        with patch.object(JsonlStore, 'write_all', side_effect=OSError('synthetic full disk')):
            with self.assertRaises(OSError): await store.reindex(10)
        self.assertEqual(vector_store.export_cache(), before)
        vector_store._load()
        self.assertEqual(vector_store.export_cache(), before)
        self.assertIsNone(store._items[0].vector_id)

    async def test_reindex_preserves_existing_task_budget(self):
        from backend.api import memory as api
        from backend import ai_governance as gov
        task = {'id': 'synthetic-existing-budget'}
        with gov.task_scope(task), patch.object(api.semantic_memory, 'reindex', AsyncMock(return_value={})) as reindex:
            before = gov.CURRENT.get()
            async def inspect(limit):
                self.assertIs(gov.CURRENT.get(), before)
                return {}
            reindex.side_effect = inspect
            await api.reindex_memory(api.ReindexRequest(limit=1))

    async def test_query_cache_expiry_uses_fresh_vector_ranking(self):
        store = SemanticMemory()
        await store.write(memory('深海设备测量声波。', id='ocean'))
        self.embed.return_value = ([0., 1.], 2)
        await store.write(memory('机场设备测量客流。', id='airport'))
        self.embed.return_value = ([1., 0.], 2)
        with patch('backend.memory.semantic.time.monotonic', return_value=100):
            self.assertEqual((await store.read('underwater acoustics', 1))[0].id, 'ocean')
        self.embed.return_value = ([0., 1.], 2)
        with patch('backend.memory.semantic.time.monotonic', return_value=161):
            self.assertEqual((await store.read('underwater acoustics', 1))[0].id, 'airport')

    async def test_key_rotation_does_not_reset_valid_coordinate_system(self):
        store = SemanticMemory()
        old = await store.write(memory('海底观测使用声学传感器。'))
        self.cfg['api_key'] = 'synthetic-rotated'
        await store.write(memory('机场客流使用红外计数器。'))
        self.assertEqual(old.vector_id, 0)
        self.assertEqual(store.retrieval_status()['indexed'], 2)

    async def test_failed_query_embedding_is_not_cached(self):
        store = SemanticMemory()
        await store.write(memory('海底观测使用声学传感器。'))
        self.embed.reset_mock()
        self.embed.side_effect = [(None, 0), ([1., 0.], 2)]
        self.assertTrue(await store.read('海底观测'))
        self.assertTrue(await store.read('海底观测'))
        self.assertEqual(self.embed.await_count, 2)

    async def test_invalid_http_embeddings_fall_back_without_exposing_response(self):
        import httpx
        from backend.llm import transport
        self.model.stop()
        for vector in (None, [], [float('nan'), 0], [0, 0], ['1', 0], [True, 0], [[1], 0]):
            with self.subTest(vector=vector):
                # The raw provider fixture deliberately permits malformed NaN JSON.
                response = httpx.Response(200, request=httpx.Request('POST', 'https://synthetic.example/embeddings'),
                                          content=json.dumps({'data': [{'embedding': vector}]}).encode())
                with patch.object(transport, '_post_model_json', AsyncMock(return_value=response)) as network:
                    self.assertEqual(await agent.llm_client.embed('synthetic query'), (None, 0))
                    self.assertEqual(network.await_count, 1)

    async def test_rebuild_after_deletion_keeps_embedding_provenance(self):
        store = SemanticMemory()
        first = await store.write(memory('海底观测使用声学传感器。'))
        await store.write(memory('机场客流使用红外计数器。'))
        await store.delete(first.id)
        vector_store._load()
        self.assertEqual(SemanticMemory().retrieval_status()['indexed'], 1)

    async def test_real_embedding_client_and_storage_with_mock_http_provider(self):
        import httpx
        from backend.llm import transport
        self.model.stop()
        async def response(url, **kwargs):
            value = kwargs['json']['input']
            vec = [0., 1.] if '机场' in value else [1., 0.]
            return httpx.Response(200, request=httpx.Request('POST', url), json={
                'data': [{'embedding': vec}], 'usage': {'prompt_tokens': 3, 'completion_tokens': 0}})
        with patch.object(transport, '_post_model_json', AsyncMock(side_effect=response)) as network:
            store = SemanticMemory()
            await store.write(memory('深海水听器检测声波。', id='ocean'))
            await store.write(memory('机场红外设备统计客流。', id='airport'))
            self.assertEqual((await store.read('underwater acoustics', 1))[0].id, 'ocean')
            self.assertEqual((await store.read('underwater acoustics', 1))[0].id, 'ocean')
            self.assertEqual(network.await_count, 3)
        from backend import ai_governance as gov
        self.assertEqual(gov.summary()['requests'], 3)

    async def test_reindex_budget_stops_before_second_provider_call(self):
        import httpx
        from backend.llm import transport
        from backend import ai_governance as gov
        self.embed.return_value = (None, 0)
        store = SemanticMemory()
        await store.write(memory('第一条合成资料。'))
        await store.write(memory('第二条合成资料。'))
        self.model.stop()
        config.update({'ai_controls': {'max_requests': 1}})
        response = httpx.Response(200, request=httpx.Request('POST', 'https://synthetic.example/embeddings'),
                                  json={'data': [{'embedding': [1., 0.]}], 'usage': {'prompt_tokens': 3, 'completion_tokens': 0}})
        with gov.task_scope({'id': 'synthetic-reindex-budget'}), patch.object(
                transport, '_post_model_json', AsyncMock(return_value=response)) as network:
            result = await store.reindex(10)
        self.assertEqual(result['completed'], 1)
        self.assertEqual(result['status']['pending'], 1)
        self.assertEqual(result['stopped'], 'embedding_unavailable_or_budget')
        self.assertEqual(network.await_count, 1)


class RetrievalAPITests(unittest.TestCase):
    setUp = account_fixtures.AccountTests.setUp
    tearDown = account_fixtures.AccountTests.tearDown
    register = account_fixtures.AccountTests.register

    def test_reindex_requires_login_and_keeps_account_and_source_boundaries(self):
        self.assertEqual(self.client.post('/api/memory/reindex', json={'limit': 1}).status_code, 401)
        self.register()
        cfg = {'base_url': 'https://synthetic.example/v1', 'api_key': 'synthetic-only', 'model': 'synthetic'}
        with patch('backend.config.Config.get_embed_cfg', return_value=cfg), patch.object(
                agent.llm_client, 'embed', AsyncMock(return_value=(None, 0))) as embed:
            saved = self.client.post('/api/memory/entry', json={'text': '个人合成资料。'}).json()
            self.assertEqual(self.client.get('/api/memory/retrieval-status').json()['pending'], 1)
            self.assertEqual(self.client.post('/api/memory/reindex', json={'limit': 51}).status_code, 422)
            self.assertEqual(self.client.post('/api/memory/reindex', json={'limit': 1}, headers={'Origin': 'https://evil.example'}).status_code, 403)
            embed.return_value = ([1., 0.], 2)
            result = self.client.post('/api/memory/reindex', json={'limit': 1})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()['completed'], 1)
            self.assertNotIn('synthetic-only', result.text)
            self.assertNotIn('synthetic.example', result.text)
            self.assertEqual(self.client.get('/api/memory/entries').json()[0]['text'], saved['text'])
            self.register('Bob', 'bob-password')
            self.assertEqual(self.client.get('/api/memory/retrieval-status').json()['total'], 0)
            self.assertEqual(self.client.post('/api/memory/reindex', json={'limit': 1}).json()['completed'], 0)

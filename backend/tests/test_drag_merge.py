"""Atomic user-directed merges, extractive grounding, undo and concurrent edits."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import HTTPException

from backend.api import knowledge as api
from backend.llm.client import ModelOutputError
from backend.memory import drag_merge as m
from backend.memory.schema import Attachment, MemoryItem
from backend.memory.semantic import semantic_memory
from backend.persistence.jsonl_store import JsonlStore
from backend.persistence.vector_store import vector_store
from backend.runtime_paths import account_scope


class DragMergeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path_patch = patch('backend.runtime_paths.ROOT_DATA_DIR', self.root)
        self.path_patch.start()
        self.scope = account_scope('drag-' + uuid4().hex)
        self.scope.__enter__()
        self.embed = patch.object(m.llm_client, 'embed', AsyncMock(return_value=(None, 0)))
        self.embed.start()
        self.model = patch.object(m.llm_client, 'chat', AsyncMock(side_effect=self.arrange))
        self.mock_model = self.model.start()

    def tearDown(self):
        self.model.stop()
        self.embed.stop()
        self.scope.__exit__(None, None, None)
        self.path_patch.stop()
        self.temp.cleanup()

    async def arrange(self, messages, **kwargs):
        segments = json.loads(messages[-1]['content'])['segments']
        return json.dumps({'title': '晨光项目合并记录', 'order': [s['id'] for s in reversed(segments)], 'conflicts': []})

    async def item(self, text='参与晨光项目。', category='project', **metadata):
        return await semantic_memory.write(MemoryItem(memory_type='semantic', storage_tier='long',
            text=text, category=category, metadata={'title': '晨光项目', **metadata}))

    async def pair(self):
        return await self.item('负责数据导入。'), await self.item('使用 Python。')

    def payload(self, source, target, **extra):
        return dict(source_id=source.id, target_id=target.id, request_id=uuid4().hex,
                    source_updated_at=source.updated_at, target_updated_at=target.updated_at) | extra

    async def all(self):
        return await semantic_memory.list_all(include_archived=True)

    async def test_merge_keeps_target_category_sources_tags_attachments_history_and_alias(self):
        target = await self.item('项目起于2025年。', category='work', confidence=.9, entities=['晨光'],
                                sources=[{'source_id': 't', 'quote': '项目起于2025年。', 'kind': 'manual'}])
        source = await self.item('采用 Python。', confidence=.7, entities=['Python'], fact_key='技术',
                                history=[{'text': '最早的项目记录', 'at': 1}])
        target.attachments = [Attachment(file_id='a', filename='证据.pdf', path='attachments/a.pdf')]
        source.attachments = [Attachment(file_id='b', filename='图.png', path='attachments/b.png')]
        target.tags, source.tags = ['研究'], ['研究', '开发']
        target.event_time, source.event_time = '2025', '2026'
        result = await m.merge(**self.payload(source, target))
        saved = MemoryItem.model_validate(result['item'])
        self.assertEqual(saved.id, target.id)
        self.assertEqual(saved.category, 'work')
        self.assertEqual(saved.tags, ['研究', '开发'])
        self.assertEqual({a.file_id for a in saved.attachments}, {'a', 'b'})
        self.assertEqual(len(saved.metadata['sources']), 2)
        self.assertEqual(len(saved.metadata['history']), 3)
        self.assertEqual(saved.metadata['confidence'], .7)
        self.assertEqual(saved.metadata['merged_event_times'], ['2025', '2026'])
        self.assertIn('技术', saved.metadata['fact_keys'])
        self.assertEqual(semantic_memory.resolve_id(source.id), target.id)
        self.assertEqual(len(await semantic_memory.list_all()), 1)
        self.assertEqual(len(await self.all()), 2)
        self.assertNotIn('merge_receipt', saved.metadata)

    async def test_model_orders_original_segments_and_missing_facts_are_added_back(self):
        target = await self.item('共同事实。\n目标独有条件：10月前完成。')
        source = await self.item('共同事实。\n来源独有数值：75.6 MB。')
        self.mock_model.side_effect = lambda messages, **kw: json.dumps({
            'title': '事实整理', 'order': [json.loads(messages[-1]['content'])['segments'][-1]['id']]})
        result = await m.merge(**self.payload(source, target))
        text = result['item']['text']
        self.assertTrue(text.startswith('来源独有数值'))
        self.assertIn('目标独有条件：10月前完成。', text)
        self.assertEqual(text.count('共同事实。'), 1)
        self.assertNotIn('编造', text)

    async def test_conflicts_keep_both_original_claims_and_old_conflicts(self):
        target = await self.item('职位是工程师。', conflicts=[{'status': 'pending', 'reason': '原待核对项'}])
        source = await self.item('同一时间职位是经理。')
        async def model(messages, **kwargs):
            ids = [s['id'] for s in json.loads(messages[-1]['content'])['segments']]
            return json.dumps({'title': '职位说法', 'order': ids, 'conflicts': [{'segment_ids': ids, 'reason': '同期职位不同，待核对'}]})
        self.mock_model.side_effect = model
        result = await m.merge(**self.payload(source, target))
        self.assertIn('工程师', result['item']['text'])
        self.assertIn('经理', result['item']['text'])
        differences = result['item']['metadata']['conflicts']
        self.assertEqual(len(differences), 2)
        self.assertTrue(all(c['status'] == 'pending' for c in differences))
        self.assertEqual(len(differences[1]['previous']), 2)

    async def test_bad_model_ids_duplicates_and_invalid_conflict_rejected_without_mutation(self):
        source, target = await self.pair()
        for value in [
            {'title': 'x', 'order': ['made-up']},
            {'title': 'x', 'order': [f'{source.id}:0', f'{source.id}:0']},
            {'title': 'x', 'order': [f'{source.id}:0'], 'conflicts': [{'segment_ids': ['bad', 'worse'], 'reason': 'x'}]},
            {'title': 'x', 'order': [f'{source.id}:0'], 'conflicts': [{'segment_ids': [f'{source.id}:0'] * 2, 'reason': 'x'}]},
        ]:
            self.mock_model.side_effect = None
            self.mock_model.return_value = json.dumps(value)
            with self.assertRaises(ValueError):
                await m.merge(**self.payload(source, target))
        self.assertEqual([it.text for it in await self.all()], [source.text, target.text])
        self.assertFalse(any('merge_receipt' in it.metadata for it in await self.all()))

    async def test_malformed_truncated_and_network_model_errors_leave_originals(self):
        source, target = await self.pair()
        for failure in [ValueError('JSON不完整'), ModelOutputError('MODEL_OUTPUT_TRUNCATED', '截断'), RuntimeError('network')]:
            self.mock_model.side_effect = failure
            with self.assertRaises(type(failure)):
                await m.merge(**self.payload(source, target))
        self.assertEqual(len(await semantic_memory.list_all()), 2)

    async def test_invalid_same_missing_stale_and_todo_inputs_do_not_call_model(self):
        source, target = await self.pair()
        for payload in [self.payload(source, source), self.payload(source, target, request_id='bad'),
                        self.payload(source, target, source_id='missing'),
                        self.payload(source, target, target_updated_at=target.updated_at - 1)]:
            with self.assertRaises(ValueError):
                await m.merge(**payload)
        source.metadata['todo_id'] = 'linked-todo'
        with self.assertRaisesRegex(ValueError, '待办'):
            await m.merge(**self.payload(source, target))
        self.mock_model.assert_not_awaited()

    async def test_attachment_overflow_rejected_before_model_or_mutation(self):
        source, target = await self.pair()
        for offset, it in enumerate([source, target]):
            it.attachments = [Attachment(file_id=str(offset * 6 + i), filename='a.pdf', path='a.pdf') for i in range(6)]
        with self.assertRaisesRegex(ValueError, '附件'):
            await m.merge(**self.payload(source, target))
        self.mock_model.assert_not_awaited()
        self.assertEqual(len(await semantic_memory.list_all()), 2)

    async def test_oversized_input_is_not_silently_truncated(self):
        source, target = await self.pair()
        source.text = '信息' * 31000
        with self.assertRaisesRegex(ValueError, '过长'):
            await m.merge(**self.payload(source, target))
        self.mock_model.assert_not_awaited()

    async def test_concurrent_edit_during_model_is_not_overwritten(self):
        source, target = await self.pair()
        async def edit_then_arrange(messages, **kwargs):
            await semantic_memory.update(target.id, {'text': '用户的新内容'})
            return await self.arrange(messages)
        self.mock_model.side_effect = edit_then_arrange
        with self.assertRaisesRegex(ValueError, '发生变化'):
            await m.merge(**self.payload(source, target))
        self.assertEqual(len(await semantic_memory.list_all()), 2)
        self.assertEqual(next(it for it in await self.all() if it.id == target.id).text, '用户的新内容')

    async def test_concurrent_delete_during_embedding_is_not_resurrected(self):
        source, target = await self.pair()
        async def delete_before_commit(text):
            await semantic_memory.delete(source.id)
            return None, 0
        with patch.object(m.llm_client, 'embed', side_effect=delete_before_commit):
            with self.assertRaisesRegex(ValueError, '发生变化'):
                await m.merge(**self.payload(source, target))
        self.assertEqual([it.id for it in await self.all()], [target.id])

    async def test_cancelled_model_does_not_mutate_or_archive_items(self):
        source, target = await self.pair()
        entered = asyncio.Event()
        async def slow(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()
        self.mock_model.side_effect = slow
        operation = asyncio.create_task(m.merge(**self.payload(source, target)))
        await entered.wait()
        operation.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await operation
        self.assertEqual(len(await semantic_memory.list_all()), 2)

    async def test_failed_disk_commit_leaves_memory_and_disk_unmodified(self):
        source, target = await self.pair()
        before = [it.model_dump() for it in await self.all()]
        with patch.object(JsonlStore, 'write_all', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                await m.merge(**self.payload(source, target))
        self.assertEqual([it.model_dump() for it in await self.all()], before)
        self.assertEqual(len(JsonlStore.read('semantic', 'long')), 2)

    async def test_retry_after_lost_response_does_not_call_model_or_merge_twice(self):
        source, target = await self.pair()
        payload = self.payload(source, target)
        first = await m.merge(**payload)
        second = await m.merge(**payload)
        self.assertEqual(first['merge_id'], second['merge_id'])
        self.assertTrue(second['already_applied'])
        self.assertEqual(self.mock_model.await_count, 1)
        self.assertEqual(len((await semantic_memory.list_all())[0].metadata['history']), 2)

    async def test_simultaneous_retry_serializes_and_pays_for_one_model_call(self):
        source, target = await self.pair()
        payload = self.payload(source, target)
        results = await asyncio.gather(m.merge(**payload), m.merge(**payload))
        self.assertEqual(self.mock_model.await_count, 1)
        self.assertEqual(sum(r['already_applied'] for r in results), 1)

    async def test_reusing_request_id_for_other_pair_is_rejected(self):
        source, target = await self.pair()
        payload = self.payload(source, target)
        await m.merge(**payload)
        other = await self.item('其他事项。')
        with self.assertRaisesRegex(ValueError, '其他合并'):
            await m.merge(**self.payload(other, target, request_id=payload['request_id']))

    async def test_undo_restores_original_content_and_is_idempotent(self):
        source, target = await self.pair()
        source.tags, target.tags = ['源'], ['目标']
        before = {it.id: (it.text, it.tags, it.category, it.updated_at) for it in await self.all()}
        result = await m.merge(**self.payload(source, target))
        await m.undo(result['merge_id'])
        self.assertEqual(len(await semantic_memory.list_all()), 2)
        self.assertEqual({it.id: (it.text, it.tags, it.category, it.updated_at) for it in await self.all()}, before)
        self.assertEqual(semantic_memory.resolve_id(source.id), source.id)
        self.assertTrue((await m.undo(result['merge_id']))['already_undone'])

    async def test_retry_of_already_undone_merge_does_not_reapply(self):
        source, target = await self.pair()
        payload = self.payload(source, target)
        result = await m.merge(**payload)
        await m.undo(result['merge_id'])
        with self.assertRaisesRegex(ValueError, '已撤销'):
            await m.merge(**payload)
        self.assertEqual(len(await semantic_memory.list_all()), 2)

    async def test_undo_does_not_overwrite_later_edit_or_deletion(self):
        source, target = await self.pair()
        result = await m.merge(**self.payload(source, target))
        await semantic_memory.update(target.id, {'text': '合并后新增的重要内容'})
        with self.assertRaisesRegex(ValueError, '后续修改'):
            await m.undo(result['merge_id'])
        self.assertEqual((await semantic_memory.list_all())[0].text, '合并后新增的重要内容')
        await semantic_memory.delete(target.id)
        with self.assertRaises(ValueError):
            await m.undo(result['merge_id'])
        self.assertEqual(await self.all(), [])

    async def test_nested_merges_undo_in_reverse_order_without_receipt_recursion(self):
        source, target = await self.pair()
        first = await m.merge(**self.payload(source, target))
        current = next(it for it in await self.all() if it.id == target.id)
        third = await self.item('项目使用雷达数据。')
        second = await m.merge(**self.payload(third, current))
        receipt = m.receipt_for(await self.all(), second['merge_id'])
        self.assertTrue(all('merge_receipt' not in row['metadata'] for row in receipt['before']))
        with self.assertRaises(ValueError):
            await m.undo(first['merge_id'])
        await m.undo(second['merge_id'])
        await m.undo(first['merge_id'])
        self.assertEqual(len(await semantic_memory.list_all()), 3)

    async def test_undo_disk_failure_preserves_merged_state(self):
        source, target = await self.pair()
        result = await m.merge(**self.payload(source, target))
        with patch.object(JsonlStore, 'write_all', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                await m.undo(result['merge_id'])
        self.assertEqual(len(await semantic_memory.list_all()), 1)
        self.assertIsNotNone(m.receipt_for(await self.all(), result['merge_id']))

    async def test_receipt_and_originals_survive_reload_and_jsonl_backup(self):
        from backend.api.backup import _memory_backup_entries
        source, target = await self.pair()
        result = await m.merge(**self.payload(source, target))
        entries, _ = _memory_backup_entries()
        data = dict(entries)['memory/memories.semantic.long.jsonl']
        self.assertIn(result['merge_id'].encode(), data)
        self.assertIn(b'merge_receipt', data)
        semantic_memory._load()
        await m.undo(result['merge_id'])
        self.assertEqual(len(await semantic_memory.list_all()), 2)

    async def test_other_account_cannot_access_or_undo_receipt(self):
        source, target = await self.pair()
        result = await m.merge(**self.payload(source, target))
        with account_scope('other-' + uuid4().hex):
            with self.assertRaises(ValueError):
                await m.undo(result['merge_id'])
            with self.assertRaises(ValueError):
                await m.merge(**self.payload(source, target))
            self.assertEqual(await semantic_memory.list_all(), [])

    async def test_dimension_change_does_not_discard_unrelated_vectors(self):
        source, target = await self.pair()
        unrelated = await self.item('其他资料。')
        unrelated.vector_id = vector_store.add(id=unrelated.id, vector=[1., 0.], dimension=2)
        matrix = vector_store.vectors
        with patch.object(m.llm_client, 'embed', AsyncMock(return_value=([1., 0., 0.], 3))):
            result = await m.merge(**self.payload(source, target))
        self.assertIs(vector_store.vectors, matrix)
        self.assertIsNone(result['item']['vector_id'])
        self.assertEqual(vector_store.index['ids'], [unrelated.id])

    async def test_undo_after_rebuild_rejects_same_id_but_different_content_vector(self):
        source, target = await self.pair()
        from backend.llm.client import embedding_space
        target.vector_id = vector_store.add(id=target.id, vector=[1., 0.], dimension=2, space=embedding_space())
        with patch.object(m.llm_client, 'embed', AsyncMock(return_value=([0., 1.], 2))):
            result = await m.merge(**self.payload(source, target))
        # Rebuild removes the original row and remaps the new target row to its old number.
        vector_store.rebuild_with({1: [0., 1.]})
        await m.undo(result['merge_id'])
        restored = next(it for it in await self.all() if it.id == target.id)
        self.assertIsNone(restored.vector_id)
        self.assertEqual(restored.text, target.text)

    async def test_merged_single_field_cannot_be_overwritten_by_later_upsert(self):
        source, target = await self.pair()
        target.metadata['key'] = '姓名'
        result = await m.merge(**self.payload(source, target))
        self.assertNotIn('key', result['item']['metadata'])
        await semantic_memory.upsert_by_key('姓名', '李华')
        current = next(it for it in await semantic_memory.list_all() if it.id == target.id)
        self.assertIn(source.text, current.text)
        self.assertIn(target.text, current.text)

    async def test_retrieval_cache_updates_after_merge_and_undo(self):
        source, target = await self.pair()
        await semantic_memory.read('数据导入', 5)
        result = await m.merge(**self.payload(source, target))
        self.assertEqual([it.id for it in await semantic_memory.read('数据导入', 5)], [target.id])
        await m.undo(result['merge_id'])
        self.assertEqual([it.id for it in await semantic_memory.read('数据导入', 5)], [source.id])

    async def test_api_requires_configuration_and_maps_errors(self):
        source, target = await self.pair()
        payload = api.DragMerge(**self.payload(source, target))
        with patch.object(api.config, 'get_llm_cfg', return_value={}):
            with self.assertRaises(HTTPException) as failure:
                await api.merge_cards(payload)
            self.assertEqual(failure.exception.status_code, 400)
        with patch.object(api.config, 'get_llm_cfg', return_value={'api_key': 'synthetic', 'base_url': 'https://unused.invalid'}):
            self.mock_model.side_effect = RuntimeError('network')
            with self.assertRaises(HTTPException) as failure:
                await api.merge_cards(payload)
            self.assertEqual(failure.exception.status_code, 502)
        self.assertEqual(len(await semantic_memory.list_all()), 2)


if __name__ == '__main__':
    unittest.main()

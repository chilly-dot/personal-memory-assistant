"""Regressions discovered using real models during final acceptance."""
import json
import unittest

from backend import agent_policy as policy
from backend.memory.knowledge import RememberInput
from backend.tests import test_conversation_agent as fixtures
from backend.tests.test_conversation_agent import decision, task


class PublicQueryTests(unittest.TestCase):
    def sample(self, text=None):
        row = task('automatic')
        row['input']['text'] = text or '公开资料验收：请查询 python-docx official documentation，并返回官方来源。'
        row['memory_sources'] = {'current': {'kind': 'user_message', 'text': row['input']['text']}}
        return row

    def test_explicit_public_query_does_not_self_match_as_private(self):
        row = self.sample()
        self.assertEqual(policy.network_review(row, 'web_search', {'query': 'python-docx official documentation'}), '')

    def test_same_words_in_private_file_still_require_consent(self):
        row = self.sample()
        row['observations'] = [{'tool': 'parse_document', 'result': {'text': '内部资料：python-docx official documentation'}}]
        self.assertTrue(policy.network_review(row, 'web_search', {'query': 'python-docx official documentation'}))

    def test_keywords_not_explicitly_requested_are_still_private(self):
        row = self.sample('官方文档笔记：python-docx official documentation 是我的内部实验内容，请整理。')
        self.assertTrue(policy.network_review(row, 'web_search', {'query': 'python-docx official documentation'}))

    def test_explicit_request_does_not_bypass_sensitive_or_long_query(self):
        for query in ['person@example.com', '13812345678', 'api_key=private', '内部内容' * 40]:
            row = self.sample('请公开搜索 ' + query)
            self.assertTrue(policy.network_review(row, 'web_search', {'query': query}))

    def test_public_marker_does_not_authorize_an_unrelated_excerpt(self):
        row = self.sample('请查询公开官方文档，另有未公开的实验结果十三个样本均需要复查。')
        self.assertTrue(policy.network_review(row, 'web_search', {'query': '未公开的实验结果十三个样本均需要复查'}))

    def test_remember_schema_accepts_category_reason(self):
        result = RememberInput.model_validate({'title': '合成记录', 'topic': '观测', 'category': '观测记录',
            'category_reason': '独立保存观测资料', 'evidence': [{'source_id': 'source', 'quote': '观测资料'}],
            'confidence': .9, 'reason': '用户明确提供'})
        self.assertEqual(result.category_reason, '独立保存观测资料')


class CategoryDecisionTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.ExecutionTests.setUp
    tearDown = fixtures.ExecutionTests.tearDown
    run_outputs = fixtures.ExecutionTests.run_outputs

    async def test_approval_record_is_visible_to_next_model_round(self):
        row, _ = await self.run_outputs(task('automatic'), [decision('write_memory', {
            'title': '观测记录', 'text': '合成观测资料', 'category': '观测新类别'})])
        self.assertEqual(row['status'], 'waiting_approval')
        pending = row['pending']
        row['status'] = 'running'
        row, model = await self.run_outputs(row, [decision('finish', message='保存完成')], pending)
        context = json.loads(model.call_args.args[0][1]['content'])
        approved = context['category_decisions'][-1]
        self.assertTrue(approved['approved'])
        self.assertEqual(approved['name'], '观测新类别')
        self.assertIn(approved['category_id'], [c['id'] for c in context['memory_categories']])
        self.assertEqual(row['status'], 'completed')

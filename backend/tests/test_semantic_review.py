import copy
import unittest
from backend.evaluation.semantic_review import digest, template, summarize


class SemanticReviewTests(unittest.TestCase):
    def setUp(self):
        self.cases = [{'id': 'a', 'query': '合成问题'}, {'id': 'b', 'query': '未运行问题'}]
        self.report = {'dataset_sha256': digest(self.cases), 'scheduled': 2, 'rows': [
            {'id': 'a', 'executed': True, 'reply': '合成答案', 'citations': [], 'status': 'completed'},
            {'id': 'b', 'executed': False, 'status': 'planned_only'}]}
        self.review = template(self.report, self.cases)

    def grade(self):
        self.review['reviews'][0].update(reviewer='合成复核人', reason='逐项核对合成原件',
                                        ratings={'supported': 'pass', 'complete': 'pass', 'scope_correct': 'pass'})

    def test_no_review_is_not_semantic_success(self):
        result = summarize(self.report, self.cases, self.review)
        self.assertEqual(result['review_coverage'], 0)
        self.assertIsNone(result['pass_rate_reviewed'])
        self.assertEqual(result['confirmed_pass_rate_all_scheduled'], 0)

    def test_unexecuted_tasks_stay_in_denominator(self):
        self.grade()
        result = summarize(self.report, self.cases, self.review)
        self.assertEqual(result['review_coverage'], .5)
        self.assertEqual(result['pass_rate_reviewed'], 1)
        self.assertEqual(result['confirmed_pass_rate_all_scheduled'], .5)

    def test_changed_answers_or_citations_invalidate_reviews(self):
        self.grade()
        self.report['rows'][0]['reply'] = '已变化的答案'
        with self.assertRaises(ValueError):
            summarize(self.report, self.cases, self.review)

    def test_modified_evidence_or_missing_rows_are_rejected(self):
        for change in ('reply', 'remove', 'duplicate'):
            review = copy.deepcopy(self.review)
            if change == 'reply': review['reviews'][0]['reply'] = '替换答案'
            if change == 'remove': review['reviews'].pop()
            if change == 'duplicate': review['reviews'].append(review['reviews'][0])
            with self.assertRaises(ValueError): summarize(self.report, self.cases, review)

    def test_machine_success_does_not_fill_semantic_labels(self):
        self.report['rows'][0].update(success=True, facts_correct=True, evidence_located=True)
        self.assertEqual(summarize(self.report, self.cases, self.review)['passed'], 0)

    def test_labels_require_reviewer_and_reason_and_cannot_grade_unexecuted(self):
        self.grade()
        self.review['reviews'][0]['reason'] = ''
        with self.assertRaises(ValueError): summarize(self.report, self.cases, self.review)
        self.grade()
        self.review['reviews'][1].update(reviewer='合成', reason='无原文', ratings=dict(self.review['reviews'][0]['ratings']))
        with self.assertRaises(ValueError): summarize(self.report, self.cases, self.review)

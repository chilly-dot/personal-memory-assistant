import unittest
from scripts.evaluate_ai_controls import retrieval_acceptance


class AIQualityGateTests(unittest.TestCase):
    def report(self):
        return {'dataset_sha256': 'frozen', 'modes': {'lexical': {
            'at_k': {'5': {'recall': .7}}, 'unanswerable_nonempty_rate': .1}}}

    def baseline(self):
        return {'version': 'fixture-v1', 'dataset_sha256': 'frozen', 'mode': 'lexical',
                'minimum_at_5': {'recall': .65}, 'max_unanswerable_nonempty_rate': .2}

    def test_fixed_dataset_regression_blocks_release(self):
        report = self.report(); report['modes']['lexical']['at_k']['5']['recall'] = .5
        self.assertFalse(retrieval_acceptance(report, self.baseline())['passed'])

    def test_changed_gold_cannot_silently_pass_old_threshold(self):
        report = self.report(); report['dataset_sha256'] = 'changed'
        self.assertFalse(retrieval_acceptance(report, self.baseline())['passed'])

    def test_negative_queries_cannot_hide_in_positive_average(self):
        report = self.report(); report['modes']['lexical']['unanswerable_nonempty_rate'] = .5
        self.assertFalse(retrieval_acceptance(report, self.baseline())['passed'])

    def test_improvement_passes_frozen_gate(self):
        self.assertTrue(retrieval_acceptance(self.report(), self.baseline())['passed'])

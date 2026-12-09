"""Golden metric examples independent of application retrieval behavior."""
import math
import unittest

from backend.evaluation.fixtures import dataset
from backend.evaluation.rag import aggregate, ranking_metrics


class RagEvaluationTests(unittest.TestCase):
    def test_rank_two_and_incomplete_recall(self):
        result=ranking_metrics(['noise','a','noise2'],['a','b'],3)
        self.assertEqual(result['hit'],1)
        self.assertEqual(result['recall'],.5)
        self.assertEqual(result['precision'],1/3)
        self.assertEqual(result['rr'],.5)
        self.assertAlmostEqual(result['ndcg'],(1/math.log2(3))/(1+1/math.log2(3)))

    def test_empty_result_is_zero(self):
        self.assertEqual(set(ranking_metrics([],['a'],5).values()),{0.0})

    def test_short_list_precision_uses_requested_cutoff(self):
        self.assertEqual(ranking_metrics(['a'],['a'],5)['precision'],.2)
        self.assertEqual(ranking_metrics(['a'],['a'],5)['ndcg'],1)

    def test_no_answer_is_not_a_failed_positive(self):
        self.assertIsNone(ranking_metrics(['noise'],[],5))
        result=aggregate([{'ids':['noise'],'relevant':[]},{'ids':['a'],'relevant':['a']}],5)
        self.assertEqual(result['n'],1)
        self.assertEqual(result['recall'],1)

    def test_duplicate_documents_not_double_counted(self):
        self.assertEqual(ranking_metrics(['a','a','b'],['a','b'],3)['recall'],1)

    def test_fixture_labels_and_archived_entry(self):
        bench=dataset();ids={r['id'] for r in bench['documents']}
        self.assertEqual(len(ids),len(bench['documents']))
        for q in bench['queries']:
            self.assertTrue(set(q['relevant'])<=ids)
            self.assertNotIn('archived',q['relevant'])
            self.assertEqual(len(q['relevant']),len(set(q['relevant'])))
        self.assertEqual(len(bench['queries']),44)
        self.assertEqual(sum(not q['relevant'] for q in bench['queries']),8)


if __name__=='__main__':unittest.main()

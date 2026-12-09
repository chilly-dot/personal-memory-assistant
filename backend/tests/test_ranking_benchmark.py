"""Independent golden math and structural checks for the new evaluation only."""
import math
import unittest

from backend.evaluation.ranking_dataset import build, corpus, validate
from backend.evaluation.ranking_metrics import bootstrap, reciprocal_rank, score


class RankingBenchmarkTests(unittest.TestCase):
    def test_graded_ndcg_does_not_reduce_partial_to_full(self):
        result=score(['partial','full'],{'partial':1,'full':2},2)
        self.assertAlmostEqual(result['ndcg'],(1+3/math.log2(3))/(3+1/math.log2(3)))
        self.assertEqual(result['precision'],1)
        self.assertEqual(score(['partial','full'],{'partial':1,'full':2},2,2)['mrr_at_k'],.5)

    def test_padding_and_ceiling_are_separate_metrics(self):
        r=score(['a'],{'a':2},20)
        self.assertEqual(r['precision'],.05)
        self.assertEqual(r['precision_ceiling'],.05)
        self.assertEqual(r['precision_ceiling_attainment'],1)

    def test_duplicates_empty_and_unknown(self):
        self.assertEqual(score(['a','a','b'],{'a':2,'b':1},3)['hits'],2)
        self.assertEqual(score([],{'a':2},5)['ndcg'],0)
        self.assertIsNone(score(['a'],{},5))
        self.assertEqual(reciprocal_rank(['z','b'],{'a':2,'b':1}),.5)

    def test_mrr_cutoff_is_distinct_from_full_mrr(self):
        ids=['n']*0+[f'n{i}' for i in range(50)]+['yes']
        self.assertEqual(score(ids,{'yes':2},50)['mrr_at_k'],0)
        self.assertEqual(reciprocal_rank(ids,{'yes':2}),1/51)

    def test_bootstrap_preserves_identical_clusters(self):
        rows=[{'cluster':str(i//2),'precision':.5,'recall':1} for i in range(20)]
        result=bootstrap(rows,['precision','recall'])
        self.assertEqual(result['precision']['low'],.5)
        self.assertEqual(result['recall']['high'],1)
        self.assertEqual(result['recall']['clusters'],10)

    def test_fixed_labels_have_actual_evidence(self):
        bench=build()
        self.assertEqual(validate(bench),[])
        self.assertEqual(len(bench['queries']),600)
        self.assertEqual(sum(not q['grades'] for q in bench['queries']),120)
        self.assertEqual(len({q['query'] for q in bench['queries']}),600)

    def test_nested_corpora_share_gold_and_insertion_order(self):
        bench=build()
        small=corpus(bench,'semantic',100,'low')
        large=corpus(bench,'semantic',1000,'low')
        self.assertTrue({r['id'] for r in small}<={r['id'] for r in large})
        self.assertEqual(len({r['id'] for r in large}),1000)
        self.assertEqual(corpus(bench,'semantic',100,'low'),corpus(bench,'semantic',100,'high'))

    def test_temporal_qrels_do_not_credit_superseded_current_fact(self):
        bench=build()
        for q in bench['queries']:
            if q['time_intent']=='current':
                self.assertTrue(all('new' in key for key in q['grades']))

    def test_latest_preferences_do_not_leak_past_answer_values(self):
        from backend.evaluation.ranking_dataset import OLD
        bench=build()
        for memory in ('semantic','episodic'):
            rows={r['id']:r for r in bench[memory+'_core']}
            prefix='sp' if memory=='semantic' else 'ep'
            for i,value in enumerate(OLD):
                self.assertNotIn(value,rows[f'{prefix}{i}new']['text'])

    def test_unrelated_daily_logs_do_not_pollute_project_categories(self):
        for memory in ('semantic','episodic'):
            rows=corpus(build(),memory,1000,'low')
            self.assertTrue(all(r['category']=='other' for r in rows if r['metadata'].get('difficulty')=='low_similarity'))

    def test_positive_queries_cover_all_seven_semantic_categories(self):
        bench=build(); docs={d['id']:d for d in bench['semantic_core']}
        categories={docs[key]['category'] for q in bench['queries'] if q['memory']=='semantic' for key in q['grades']}
        self.assertEqual(categories,{'info','project','work','honor','skill','preference','other'})


if __name__=='__main__':unittest.main()

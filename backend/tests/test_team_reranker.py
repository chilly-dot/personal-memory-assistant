import unittest
from backend.team_reranker import promote


class SelectivePromotionTests(unittest.TestCase):
    def test_clear_signal_promotes_one_and_keeps_other_positions(self):
        matches=[{'id':str(i)} for i in range(20)]
        actual,changed=promote(matches,[2.,5.,1.,0.])
        self.assertTrue(changed)
        self.assertEqual([r['id'] for r in actual],['1','0',*map(str,range(2,20))])
        self.assertEqual(matches[0]['id'],'0')

    def test_negative_and_ambiguous_scores_preserve_baseline(self):
        matches=[{'id':'a'},{'id':'b'}]
        for scores in ([-4.,-1.], [8.,9.], [9.,8.], []):
            self.assertEqual(promote(matches,scores),(matches,False))


if __name__=='__main__':unittest.main()

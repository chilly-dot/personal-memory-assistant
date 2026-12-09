"""Ranking must not depend on batch peers, cache history or random row IDs."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from backend import team_semantic as semantic


@unittest.skipUnless(semantic.available(),'Optional verified local model is required')
class ActualEncodingStabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model=semantic.encoder()

    def test_passage_vector_is_independent_of_batch_padding_and_peers(self):
        model=self.model
        text='passage: Weekend access\nWeekend visitors need approval three working days before arrival.'
        alone=model.encode([text])[0]
        mixed=model.encode(['query: 周末访客审批需要多久？',text,'passage: '+('Unrelated layout information. '*180)])
        model.np.testing.assert_array_equal(alone,mixed[1])

    def test_warmed_subset_and_version_change_do_not_change_other_vectors(self):
        model=self.model
        from backend.evaluation.team_language_challenge import dataset
        docs=[dict(d,space='encoding-test',version=1) for d in dataset()[0][:16]]
        # Use a disposable cache, leaving other tests' model cache untouched.
        from collections import OrderedDict
        with patch.object(model,'cache',OrderedDict()),patch.object(model,'cache_bytes',0):
            cold={d['id']:item for d,item,_ in model.documents(docs)}
            model.cache.clear();model.cache_bytes=0
            model.document(docs[3])
            changed=dict(docs[1],version=2,body=docs[1]['body']+' Additional policy note.')
            model.document(changed)
            warm={d['id']:item for d,item,_ in model.documents(list(reversed(docs)))}
            for ident in cold:
                self.assertEqual(cold[ident][0],warm[ident][0])
                model.np.testing.assert_array_equal(cold[ident][1],warm[ident][1])


class ContentTieBreakTests(unittest.TestCase):
    def test_equal_scores_use_content_before_database_ids(self):
        import numpy as np
        model=SimpleNamespace(np=np,encode=lambda texts:np.asarray([[1.,0.]],dtype=np.float32),
            documents=lambda docs:((d,([(0,len(d['body']))],np.asarray([[1.,0.]],dtype=np.float32)),False) for d in docs))
        docs=[{'id':'aaa','space':'s','version':1,'title':'Policy A','body':'First unrelated English policy.'},
              {'id':'zzz','space':'s','version':1,'title':'Policy B','body':'Second unrelated English policy.'}]
        with patch.object(semantic,'available',return_value=True),patch.object(semantic,'encoder',return_value=model):
            first=semantic.search(docs,'政策解释是什么？',8)
            swapped=[dict(d,id='zzz' if d['id']=='aaa' else 'aaa') for d in reversed(docs)]
            second=semantic.search(swapped,'政策解释是什么？',8)
        by_id={d['id']:d['title'] for d in docs};new_ids={d['id']:d['title'] for d in swapped}
        self.assertEqual([by_id[r['id']] for r in first],[new_ids[r['id']] for r in second])
        self.assertNotEqual([r['id'] for r in first],[r['id'] for r in second])


if __name__=='__main__':unittest.main()

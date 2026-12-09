"""Cache invalidation, live permissions and local inference lifecycle."""
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from backend import collaboration as teams,team_semantic as semantic
from backend.runtime_paths import account_scope
from backend.tests import test_teams as fixtures


class TeamSpeedSemanticTests(unittest.TestCase):
    setUp=fixtures.TeamTests.setUp
    tearDown=fixtures.TeamTests.tearDown
    join=fixtures.TeamTests.join

    def test_unverified_model_is_rejected_before_loading_runtime(self):
        directory=self.root/'unverified-model';directory.mkdir()
        for name in semantic.FILES:(directory/name).write_bytes(b'synthetic invalid artifact')
        with self.assertRaisesRegex(ValueError,'checksum mismatch'):semantic.verify_files(directory)

    def test_cache_reuses_results_but_not_mutations_versions_or_deletions(self):
        with account_scope(self.ids[0]):
            doc=teams.save_document(self.space,'赤杉计划','赤杉计划地点青谷港')
            first={};a=teams.search(self.space,'赤杉计划',8,diagnostics=first)
            second={};b=teams.search(self.space,'赤杉计划',20,diagnostics=second)
            self.assertFalse(first['cache_hit']);self.assertTrue(second['cache_hit'])
            self.assertEqual(a,b[:8]);a[0]['text']='caller mutation'
            self.assertNotEqual(teams.search(self.space,'赤杉计划')[0]['text'],'caller mutation')
            teams.save_document(self.space,'赤杉计划','赤杉计划迁往清川港',doc['id'],1)
            after={};row=teams.search(self.space,'赤杉计划',diagnostics=after)[0]
            self.assertFalse(after['cache_hit']);self.assertEqual(row['version'],2);self.assertIn('清川港',row['text'])
            teams.remove_document(doc['id'],2)
            self.assertEqual(teams.search(self.space,'赤杉计划'),[])

    def test_cached_search_still_checks_live_membership_and_other_space(self):
        self.join()
        with account_scope(self.ids[0]):
            teams.save_document(self.space,'专有资料赤杉','只在授权空间')
            teams.search(self.space,'专有资料赤杉')
            private=teams.create_org('Other space')
            self.assertEqual(teams.search(private['space_id'],'专有资料赤杉'),[])
        with account_scope(self.ids[1]):
            self.assertTrue(teams.search(self.space,'专有资料赤杉'))
        self.a.delete(f'/api/teams/organizations/{self.org}/members/{self.ids[1]}')
        with account_scope(self.ids[1]):
            with self.assertRaises(HTTPException) as error:teams.search(self.space,'专有资料赤杉')
            self.assertEqual(error.exception.status_code,404)

    def test_optional_model_failure_preserves_search(self):
        with account_scope(self.ids[0]):
            teams.save_document(self.space,'English evidence','The approval period lasts twelve days.')
            with patch.object(semantic,'available',return_value=True),patch.object(semantic,'search',side_effect=ValueError('synthetic')):
                diagnostics={}
                self.assertEqual(teams.search(self.space,'审批周期',diagnostics=diagnostics),[])
                self.assertEqual(diagnostics['semantic_status'],'unavailable')
                self.assertTrue(teams.search(self.space,'English evidence'))

    def test_direct_space_move_invalidates_the_old_spaces_cached_results(self):
        with account_scope(self.ids[0]):
            doc=teams.save_document(self.space,'赤杉资料','原始授权空间')
            teams.search(self.space,'赤杉资料')
            other=teams.create_org('Private destination')
            with teams.transaction() as db:
                db.execute('UPDATE documents SET space=? WHERE id=?',(other['space_id'],doc['id']))
            self.assertEqual(teams.search(self.space,'赤杉资料'),[])

    def test_inference_does_not_hold_writer_lock_and_stale_version_is_rejected(self):
        with account_scope(self.ids[0]):
            doc=teams.save_document(self.space,'English evidence','The approval period lasts twelve days.')
            def infer(documents,query,k,diagnostics):
                # A separate production transaction must be able to write now.
                teams.save_document(self.space,'English evidence','A new source has replaced the old one.',doc['id'],1)
                return [{'id':doc['id'],'version':1,'semantic_score':.9,'span':(0,len(doc['body']))}]
            with patch.object(semantic,'available',return_value=True),patch.object(semantic,'search',side_effect=infer):
                self.assertEqual(teams.search(self.space,'审批周期'),[])

    def test_permission_revoked_during_inference_is_rechecked(self):
        self.join()
        with account_scope(self.ids[0]):doc=teams.save_document(self.space,'English evidence','The approval period lasts twelve days.')
        def infer(documents,query,k,diagnostics):
            self.a.delete(f'/api/teams/organizations/{self.org}/members/{self.ids[1]}')
            return [{'id':doc['id'],'version':1,'semantic_score':.9,'span':(0,len(doc['body']))}]
        with account_scope(self.ids[1]),patch.object(semantic,'available',return_value=True),patch.object(semantic,'search',side_effect=infer):
            with self.assertRaises(HTTPException):teams.search(self.space,'审批周期')

    def test_identifiers_do_not_trigger_semantic_guessing(self):
        with account_scope(self.ids[0]),patch.object(semantic,'available',return_value=True),patch.object(semantic,'search') as infer:
            teams.save_document(self.space,'English evidence','The approval period lasts twelve days.')
            self.assertEqual(teams.search(self.space,'MISSING-786 审批周期'),[])
            infer.assert_not_called()

    def test_standalone_acronym_does_not_translate_into_unrelated_sources(self):
        with account_scope(self.ids[0]),patch.object(semantic,'available',return_value=True),patch.object(semantic,'search') as infer:
            teams.save_document(self.space,'中文政策','仅包含无关内容')
            for query in ('AIGC','GPU','ISO-9001','different','陌词'):
                self.assertEqual(teams.search(self.space,query),[])
            infer.assert_not_called()

    def test_rare_title_entity_anchors_preserve_multi_part_lexical_results(self):
        with account_scope(self.ids[0]),patch.object(semantic,'available',return_value=True),patch.object(semantic,'search') as infer:
            doc=teams.save_document(self.space,'银杉工程执行说明','银杉工程地点为青谷港，由合成成员负责。')
            for i in range(12):teams.save_document(self.space,'青杉工程工作记录 '+str(i),'一般设备检查记录')
            teams.save_document(self.space,'English policy','Equipment operating policy and allowance notes.')
            detail={}
            rows=teams.search(self.space,'汇总银杉工程的地点、考勤规范以及负责联系的人员安排。',8,diagnostics=detail)
            self.assertTrue(any(r['id']==doc['id'] for r in rows))
            self.assertLess(max(r['query_coverage'] for r in rows),.75)
            self.assertEqual(len(detail['anchor_terms']),1)
            infer.assert_not_called()

    @unittest.skipUnless(semantic.available(),'Optional pinned local embedding model is not installed')
    def test_real_model_recovers_all_original_cross_script_cases_at_8(self):
        from backend.evaluation.team_dataset import dataset
        from backend.evaluation.team_evidence import verify_result
        docs,cases=dataset();mapping={}
        with account_scope(self.ids[0]):
            for doc in docs:
                if doc['id'].startswith('english-'):mapping[doc['id']]=teams.save_document(self.space,doc['title'],doc['body'])
            for case in cases:
                if case['kind']!='semantic_gap':continue
                gold=mapping[next(iter(case['grades']))]
                results=teams.search(self.space,case['query'],8)
                found=next(r for r in results if r['id']==gold['id'])
                verify_result(found,gold)
            original=mapping['english-0']
            updated=teams.save_document(self.space,original['title'],'North unit: on-call allowance is now 999 CNY per shift.',original['id'],1)
            found=next(r for r in teams.search(self.space,'北方小组的值守补贴标准是什么？',8) if r['id']==original['id'])
            self.assertEqual(found['version'],2);verify_result(found,updated)
            teams.remove_document(original['id'],2)
            self.assertNotIn(original['id'],[r['id'] for r in teams.search(self.space,'北方小组的值守补贴标准是什么？',8)])


if __name__=='__main__':unittest.main()

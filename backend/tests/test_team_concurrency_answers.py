"""Real interleavings and spending limits; model calls are never made here."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import tempfile
import threading
from pathlib import Path
import unittest
from unittest.mock import patch
from backend import collaboration as teams,team_retrieval as retrieval
from backend.runtime_paths import account_scope
from backend.tests import test_teams as fixtures
from backend.evaluation.model_budget import Ledger,EvaluationBudgetExceeded
from backend.evaluation.team_answers import dataset,score_answer,summarize,normalize


class ReadSnapshotTests(unittest.TestCase):
    setUp=fixtures.TeamTests.setUp
    tearDown=fixtures.TeamTests.tearDown
    join=fixtures.TeamTests.join

    def test_concurrent_http_requests_keep_cookie_and_space_authorization(self):
        self.join()
        with account_scope(self.ids[0]):doc=teams.save_document(self.space,'赤杉计划','赤杉计划地点为青谷港')
        # One shared ASGI portal, distinct cookies, actual authentication middleware.
        with self.a:
            def request(i):
                identity=self.ids[0] if i%2==0 else self.ids[2]
                client=self.a if i%2==0 else self.e
                response=self.a.get(f'/api/teams/spaces/{self.space}/search',params={'q':'赤杉计划'},
                    headers={'cookie':'; '.join(f'{k}={v}' for k,v in client.cookies.items())})
                if identity==self.ids[0]:
                    self.assertEqual(response.status_code,200,response.text)
                    self.assertEqual(response.json()['results'][0]['id'],doc['id'])
                else:self.assertEqual(response.status_code,404,response.text)
            with ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(request,range(24)))

    def test_read_snapshot_is_enforced_read_only(self):
        with teams.read_transaction() as db:
            with self.assertRaises(sqlite3.OperationalError):db.execute('DELETE FROM documents')

    def test_two_uncached_readers_enter_candidate_search_together(self):
        self.join();barrier=threading.Barrier(2);original=retrieval.candidates
        with account_scope(self.ids[0]):teams.save_document(self.space,'赤杉计划地点','赤杉计划地点为青谷港')
        def candidates(*args,**kwargs):
            barrier.wait(timeout=5)
            return original(*args,**kwargs)
        def read(i):
            with account_scope(self.ids[i]):return teams.search(self.space,'赤杉计划地点 '+('x'*(i+1)))
        with patch.object(retrieval,'candidates',candidates),ThreadPoolExecutor(max_workers=2) as pool:
            self.assertTrue(all(pool.map(read,(0,1))))

    def test_writer_can_commit_during_lexical_snapshot_and_old_result_is_dropped(self):
        with account_scope(self.ids[0]):doc=teams.save_document(self.space,'赤杉计划','赤杉计划地点青谷港')
        original=retrieval.candidates
        def candidates(*args,**kwargs):
            rows=original(*args,**kwargs)
            def write():
                with account_scope(self.ids[0]):teams.save_document(self.space,'赤杉计划','赤杉计划地点清川港',doc['id'],1)
            with ThreadPoolExecutor(max_workers=1) as pool:pool.submit(write).result(timeout=5)
            return rows
        with account_scope(self.ids[0]),patch.object(retrieval,'candidates',candidates):
            self.assertEqual(teams.search(self.space,'赤杉计划'),[])
        with account_scope(self.ids[0]):self.assertIn('清川港',teams.search(self.space,'赤杉计划')[0]['text'])

    def test_revocation_during_lexical_read_is_rechecked(self):
        self.join()
        with account_scope(self.ids[0]):teams.save_document(self.space,'赤杉计划','赤杉计划地点青谷港')
        original=retrieval.candidates
        def candidates(*args,**kwargs):
            rows=original(*args,**kwargs)
            with account_scope(self.ids[0]):teams.change_member(self.org,self.ids[1],None)
            return rows
        from fastapi import HTTPException
        with account_scope(self.ids[1]),patch.object(retrieval,'candidates',candidates):
            with self.assertRaises(HTTPException) as error:teams.search(self.space,'赤杉计划')
            self.assertEqual(error.exception.status_code,404)


class EvaluationBudgetTests(unittest.TestCase):
    def test_date_aliases_are_equivalent_without_changing_wrong_dates(self):
        self.assertEqual(normalize('2027年3月11日 17：30'),normalize('2027-03-11 17:30'))
        self.assertNotEqual(normalize('2027年3月12日 17：30'),normalize('2027-03-11 17:30'))

    def test_unfinished_questions_stay_in_evaluation_denominator(self):
        _,cases=dataset();result=summarize(cases,[])
        self.assertEqual(result['planned_questions'],26)
        self.assertEqual(result['deterministic_pass_rate'],0)
        self.assertEqual(result['answerable_fact_recall_macro'],0)

    def test_mixed_language_query_can_consider_both_script_sources(self):
        from backend.team_semantic import opposite_script
        self.assertTrue(opposite_script('Night shift 的交通补贴多少','夜班交通补贴为每班四十五元'))
        self.assertTrue(opposite_script('Night shift 的交通补贴多少','Night shift allowance is forty five yuan'))
        self.assertFalse(opposite_script('交通补贴多少','夜班交通补贴为每班四十五元'))
    def test_reservation_survives_unknown_request_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'budget.sqlite3';ledger=Ledger(path,.025)
            body={'model':'deepseek-flash','thinking':{'type':'disabled'},'messages':[{'role':'user','content':'synthetic'}],'max_tokens':1500}
            ticket=ledger.reserve(body);ledger.settle(ticket)
            reopened=Ledger(path,.025)
            self.assertEqual(reopened.summary()['uncertain_requests'],1)
            with self.assertRaises(EvaluationBudgetExceeded):reopened.reserve(body)
            with self.assertRaises(ValueError):Ledger(path,8)

    def test_parallel_reservations_cannot_overspend_and_usage_settles_once(self):
        with tempfile.TemporaryDirectory() as folder:
            ledger=Ledger(Path(folder)/'budget.sqlite3',.025)
            body={'model':'deepseek-flash','thinking':{'type':'disabled'},'max_tokens':1500}
            def request(i):
                try:return ledger.reserve(body)
                except EvaluationBudgetExceeded:return None
            with ThreadPoolExecutor(max_workers=8) as pool:ids=[v for v in pool.map(request,range(8)) if v]
            self.assertEqual(len(ids),1)
            ledger.settle(ids[0],{'prompt_tokens':100,'completion_tokens':20})
            self.assertLess(ledger.summary()['conservative_cost_cny'],.025)
            with self.assertRaises(ValueError):ledger.settle(ids[0],{'prompt_tokens':0,'completion_tokens':0})

    def test_answer_labels_do_not_score_unrelated_or_forged_citations_as_correct(self):
        docs,cases=dataset();self.assertEqual(len(cases),26)
        case=cases[0];mapping={next(iter(case['grades'])):'real'}
        task={'status':'completed','reply':case['facts'][0][0], 'quality':{'cited_sources':['team:space:forged']},'memory_sources':{}}
        score=score_answer(case,task,mapping)
        self.assertFalse(score['deterministic_pass']);self.assertEqual(score['citation_validity'],0)


if __name__=='__main__':unittest.main()

import asyncio
import os
from contextlib import closing
import sqlite3
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from backend import collaboration as teams,team_semantic as semantic,team_semantic_warmup as warmup
from backend.runtime_paths import account_scope
from backend.tests import test_teams as fixtures


class WorkerLifecycleTests(unittest.TestCase):
    def test_bounded_coalescing_and_shutdown(self):
        entered=Event();release=Event()
        def prepare(job):entered.set();release.wait(5)
        worker=warmup.Worker('.',prepare)
        try:
            worker.enqueue({'id':'first','space':'s','version':1},'account');self.assertTrue(entered.wait(5))
            for i in range(160):worker.enqueue({'id':str(i),'space':'s','version':1},'account')
            worker.enqueue({'id':'latest','space':'s','version':2},'account')
            worker.enqueue({'id':'latest','space':'s','version':3},'account')
            with worker.condition:
                self.assertEqual(len(worker.pending),128);self.assertEqual(worker.pending['latest'][2],3)
                self.assertGreater(worker.dropped,0)
        finally:release.set();worker.stop()
        self.assertFalse(worker.thread.is_alive());self.assertEqual(len(worker.pending),0)

    def test_lifespan_registers_and_stops_background_work(self):
        from backend.main import app,app_lifespan
        async def exercise():
            async with app_lifespan(app):pass
        with patch.dict(os.environ,{'PM_SERVER_ORIGINS':'https://team.test'}),patch('backend.main.server_mode.enabled',return_value=True),patch.object(warmup,'start') as start,patch.object(warmup,'stop') as stop:
            asyncio.run(exercise());start.assert_called_once();stop.assert_called_once()


class WarmupAuthorizationTests(unittest.TestCase):
    setUp=fixtures.TeamTests.setUp
    tearDown=fixtures.TeamTests.tearDown
    join=fixtures.TeamTests.join

    def test_enqueue_occurs_after_committed_save(self):
        observed=[]
        def enqueue(root,doc,account):
            with closing(sqlite3.connect(root/'teams.sqlite3')) as db:observed.append(db.execute('SELECT version FROM documents WHERE id=?',(doc['id'],)).fetchone()[0])
        with account_scope(self.ids[0]),patch.object(warmup,'enqueue',side_effect=enqueue):
            teams.save_document(self.space,'Synthetic evidence','English policy information.')
        self.assertEqual(observed,[1])

    def test_warmup_ignores_stale_versions_and_revoked_members(self):
        self.join()
        with account_scope(self.ids[0]):doc=teams.save_document(self.space,'Synthetic evidence','English policy information.')
        worker=warmup.Worker(self.root,lambda job:None);model=SimpleNamespace(document=Mock())
        try:
            with patch.object(semantic,'available',return_value=True),patch.object(semantic,'encoder',return_value=model):
                worker._prepare((doc['id'],self.space,2,self.ids[1]));model.document.assert_not_called()
                worker._prepare((doc['id'],self.space,1,self.ids[1]));model.document.assert_called_once()
                self.assertEqual(model.document.call_args.args[0]['_vector_cache_root'],str(self.root.resolve()))
                model.document.reset_mock()
                self.a.delete(f'/api/teams/organizations/{self.org}/members/{self.ids[1]}')
                worker._prepare((doc['id'],self.space,1,self.ids[1]));model.document.assert_not_called()
        finally:worker.stop()


if __name__=='__main__':unittest.main()

import asyncio,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,AsyncMock
from fastapi.testclient import TestClient
from backend import stream_journal as journal,live_output
from backend.job_agent import TaskStore
from backend.runtime_paths import account_scope

def row(identity='task'):
    return {'id':identity,'kind':'conversation','input':{'text':'synthetic'},'status':'running','phase':'planning','calls':1,'stream_run_id':'run-1','reasoning':'','reply':'','events':[],'created_at':'2026-12-14T00:00:00','updated_at':'2026-12-14T00:00:00','error':''}

class JournalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=TaskStore(Path(self.temp.name)/'tasks.sqlite3');self.task=row();self.store.save(self.task);live_output.begin(self.task,self.store)
    def tearDown(self):self.temp.cleanup()
    def test_reconnect_delta_duplicates_and_restart_snapshot(self):
        state=journal.replay(self.store,'task')[1];cursor=state['epoch']+':'+str(state['seq'])
        for answer in ('一','一二','一二😀'):live_output.update(self.task,{'reasoning':'依据','answer':answer},'',self.store)
        frames,latest=journal.replay(self.store,'task',cursor)
        self.assertTrue(all(f['type']=='patch' for f in frames))
        for frame in frames:state=journal.apply(state,frame)
        self.assertEqual(state['answer'],'一二😀');self.assertEqual(state['seq'],latest['seq'])
        journal.cache.clear();self.assertEqual(journal.replay(self.store,'task')[1]['answer'],'一二😀')
        self.assertEqual(journal.replay(self.store,'task',latest['epoch']+':'+str(latest['seq']))[0],[])
    def test_retention_gap_replaces_with_snapshot_and_limits_events(self):
        for i in range(300):live_output.update(self.task,{'reasoning':'r','answer':'x'*(i+1)},'',self.store)
        frames,state=journal.replay(self.store,'task','invalid:1');self.assertEqual(frames[0]['type'],'snapshot');self.assertEqual(state['answer'],'x'*300)
        with self.store.connection() as db:self.assertLessEqual(db.execute('SELECT COUNT(*) FROM stream_events').fetchone()[0],256)
        journal.cache.clear();self.assertEqual(journal.replay(self.store,'task')[1]['answer'],'x'*300)
    def test_cancel_checkpoint_survives_late_delta_and_keeps_partial(self):
        live_output.update(self.task,{'reasoning':'reason','answer':'unfinished'},'',self.store)
        self.task.update(status='cancelled');self.store.save(self.task)
        live_output.update(self.task,{'reasoning':'late','answer':'must not replace'},'',self.store)
        latest=journal.replay(self.store,'task')[1];self.assertTrue(latest['final']);self.assertFalse(latest['verified']);self.assertEqual(latest['answer'],'unfinished')
        self.task.update(status='running',stream_run_id='run-2',calls=2);self.store.save(self.task);live_output.begin(self.task,self.store)
        latest=journal.replay(self.store,'task')[1];self.assertEqual(latest['answer'],'');self.assertEqual(latest['run_id'],'run-2')
    def test_task_and_terminal_stream_commit_roll_back_together(self):
        before=self.store.get('task')
        self.task.update(status='completed',reply='final')
        with patch.object(journal,'record_task',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):self.store.save(self.task)
        self.assertEqual(self.store.get('task')['status'],before['status']);self.assertFalse(journal.replay(self.store,'task')[1]['final'])

class StartReceiptTests(unittest.TestCase):
    def setUp(self):
        from backend.main import app
        self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name)
        from types import SimpleNamespace
        self.patches=[patch('backend.runtime_paths.ROOT_DATA_DIR',root),patch('backend.accounts.ROOT_DATA_DIR',root),patch('backend.api.conversation_agent.config',SimpleNamespace(get_llm_cfg=lambda:{'base_url':'https://synthetic.invalid','api_key':'synthetic'}))]
        for p in self.patches:p.start()
        self.client=TestClient(app);result=self.client.post('/api/auth/register',json={'username':'ReceiptAlice','password':'synthetic-password'});self.account=result.json()['account']['id']
        self.launches=0
        def launch(store,task,approved=None):
            self.launches+=1;task.update(status='completed',reply='synthetic',stream_run_id='run');store.save(task)
        p=patch('backend.conversation_agent.launch',side_effect=launch);p.start();self.patches.append(p)
    def tearDown(self):
        self.client.close()
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def test_100_lost_start_responses_replayed_once_and_content_conflicts_rejected(self):
        for i in range(100):
            payload={'text':'synthetic '+str(i),'request_id':f'request-{i:024d}'}
            first=self.client.post('/api/conversation-agent/tasks',json=payload);self.assertEqual(first.status_code,202,first.text)
            for _ in range(2):self.assertEqual(self.client.post('/api/conversation-agent/tasks',json=payload).json()['id'],first.json()['id'])
            self.assertEqual(self.client.get('/api/conversation-agent/requests/'+payload['request_id']).json()['id'],first.json()['id'])
            self.assertEqual(self.client.post('/api/conversation-agent/tasks',json={**payload,'text':'changed'}).status_code,409)
        self.assertEqual(self.launches,100)
        with account_scope(self.account):self.assertEqual(len(TaskStore().all()),100)
    def test_receipt_rollback_and_deleted_task_never_relaunch(self):
        from backend import agent_start_requests as requests
        with account_scope(self.account):
            store=TaskStore();task=row('reserved');task['status']='created'
            with patch.object(journal,'record_task',side_effect=OSError('disk')):
                with self.assertRaises(OSError):requests.reserve(store,task,'rollback-request-1','hash')
            self.assertIsNone(requests.lookup(store,'rollback-request-1'));self.assertIsNone(store.get('reserved'))
            requests.reserve(store,task,'reserved-request-1','hash')
            self.assertEqual(requests.lookup(store,'reserved-request-1')['status'],'interrupted')
            with store.connection() as db:db.execute('DELETE FROM tasks WHERE id=?',('reserved',))
            from fastapi import HTTPException
            with self.assertRaises(HTTPException):requests.lookup(store,'reserved-request-1')
        self.assertEqual(self.launches,0)
    def test_receipts_and_streams_are_account_isolated(self):
        payload={'text':'synthetic','request_id':'same-request-12345678'}
        self.client.post('/api/conversation-agent/tasks',json=payload)
        self.client.post('/api/auth/register',json={'username':'ReceiptBob','password':'synthetic-password'})
        self.assertEqual(self.client.get('/api/conversation-agent/requests/'+payload['request_id']).status_code,404)
        second=self.client.post('/api/conversation-agent/tasks',json=payload);self.assertEqual(second.status_code,202,second.text)
        self.assertEqual(self.launches,2)

class ObserverTests(unittest.IsolatedAsyncioTestCase):
    async def test_ten_updates_do_not_reread_full_task_per_packet_and_release_observer(self):
        from types import SimpleNamespace
        from backend.api.conversation_agent import task_stream
        with tempfile.TemporaryDirectory() as folder,account_scope('observer-test'):
            store=TaskStore(Path(folder)/'tasks.sqlite3');task=row();store.save(task);live_output.begin(task,store)
            request=SimpleNamespace(cookies={},is_disconnected=AsyncMock(return_value=False))
            with patch('backend.api.conversation_agent.get_task',return_value=(store,task)) as read,patch('backend.accounts.authenticated',return_value={'id':'observer-test'}):
                response=await task_stream('task',request,protocol=2);iterator=response.body_iterator
                await anext(iterator)
                for i in range(10):
                    live_output.update(task,{'reasoning':'依据','answer':'字'*(i+1)},'',store)
                    await anext(iterator)
                task.update(status='completed',reply='字'*10);store.save(task)
                frame=await anext(iterator);self.assertTrue(json.loads(frame.split('data: ',1)[1])['final'])
                with self.assertRaises(StopAsyncIteration):await anext(iterator)
                self.assertLessEqual(read.call_count,3)
                self.assertNotIn(journal.key(store,'task'),journal.signals)

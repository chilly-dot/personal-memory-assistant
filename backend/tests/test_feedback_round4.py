import unittest
from unittest.mock import patch,AsyncMock
from backend import conversation_agent as agent,job_agent as jobs,agent_feedback,agent_retry
from backend.tests import test_conversation_agent as fixtures,test_general_tools as general_fixtures
from backend.runtime_paths import account_scope

class FeedbackEndpoints(unittest.TestCase):
    setUp=fixtures.EndpointTests.setUp
    tearDown=fixtures.EndpointTests.tearDown
    register=fixtures.EndpointTests.register
    def test_private_minimal_feedback_and_explicit_review_export(self):
        alice=self.register('FeedbackAlice');row=fixtures.task();row['input']['text']='private-original-marker'
        with account_scope(alice):jobs.TaskStore().save(row)
        base='/api/conversation-agent/tasks/'+row['id']+'/feedback'
        result=self.client.post(base,json={'category':'missing_step'});self.assertEqual(result.status_code,201)
        saved=result.json();self.assertNotIn('private-original-marker',str(saved));self.assertEqual(saved['note'],'');self.assertIsNone(saved['sample'])
        url=base+'/'+saved['id']+'/sample'
        self.assertEqual(self.client.get(url).status_code,409)
        payload={'query':'合成通知截止是什么时间','expected_terms':['18:00'],'reviewed':False}
        self.assertEqual(self.client.post(url,json=payload).status_code,422)
        for secret in ['C:/Users/person/secret.txt','a@example.com','13812345678','api_key=private','sk-abcdefghijklmnop']:
            self.assertEqual(self.client.post(url,json={**payload,'reviewed':True,'query':'示例 '+secret}).status_code,422)
        self.assertEqual(self.client.post(url,json={**payload,'reviewed':True}).status_code,200)
        export=self.client.get(url);self.assertEqual(export.status_code,200)
        self.assertEqual(export.json()['expected_terms'],['18:00']);self.assertNotIn('task_id',export.json());self.assertNotIn('note',export.json())
        self.register('FeedbackBob');self.assertEqual(self.client.get(url).status_code,404)
        self.assertEqual(self.client.post(base,json={'category':'other'}).status_code,404)

    def test_feedback_cannot_be_exported_through_another_task(self):
        alice=self.register('FeedbackTask');one=fixtures.task();two=fixtures.task()
        with account_scope(alice):
            store=jobs.TaskStore();store.save(one);store.save(two);f=agent_feedback.create(one['id'],{'category':'other'})
        url=f'/api/conversation-agent/tasks/{two["id"]}/feedback/{f["id"]}/sample'
        self.assertEqual(self.client.get(url).status_code,404)

class RetryAndSearch(unittest.IsolatedAsyncioTestCase):
    setUp=general_fixtures.GeneralToolsTests.setUp
    tearDown=general_fixtures.GeneralToolsTests.tearDown
    async def test_long_document_query_preserves_exact_location(self):
        from backend.api.attachments import save_upload
        meta=save_upload('long.txt',None,(('无关背景\n'*210)+'报名截止18:00。\n参会14:00。').encode())
        args=agent.TOOLS.validate('parse_document',{'file_id':meta['file_id'],'query':'报名 截止'})
        store=jobs.TaskStore();store.save(self.row);r=await agent.perform(store,self.row,'parse_document',args)
        self.assertIn('18:00',r['text']);self.assertEqual(r['evidence'][0]['locator']['line'],211);self.assertGreater(r['offset'],0)
        self.assertIn('不代表全文',r['search_note'])
        with self.assertRaises(ValueError):await agent.execute(self.row,'parse_document',{**args,'query':'missing'})

    async def test_identical_failure_stops_after_three_even_between_reads(self):
        self.row['status']='running';store=jobs.TaskStore();store.save(self.row)
        with patch.object(agent,'execute',AsyncMock(return_value={'error':'synthetic unavailable'})):
            for i in range(3):
                await agent.perform(store,self.row,'list_todos',{})
                if i<2:agent_retry.observe(self.row,'search_memory',{}, {'items':[]})
        self.assertEqual(self.row['status'],'paused');self.assertTrue(self.row['retry_pause'])

    async def test_long_sequential_read_keeps_tail_and_refines_quote_line(self):
        from backend.api.attachments import save_upload
        from backend import document_evidence
        meta=save_upload('notice.txt',None,(('背景内容\n'*210)+'报名截止18:00。').encode())
        store=jobs.TaskStore();store.save(self.row)
        result=await agent.perform(store,self.row,'parse_document',agent.TOOLS.validate('parse_document',{'file_id':meta['file_id']}))
        self.assertIn('18:00',result['text']);self.assertLessEqual(len(result['evidence']),16)
        sid=result['evidence'][-1]['source_id']
        citation=document_evidence.build(self.row,[{'source_id':sid,'quote':'报名截止18:00。','claim':'报名截止18:00。'}],'报名截止18:00。')[0]
        self.assertEqual(citation['locator']['line'],211)

    async def test_different_arguments_and_valid_empty_results_do_not_pause(self):
        self.row['status']='running'
        for i in range(5):agent_retry.observe(self.row,'parse_document',{'offset':i},{'error':'missing'})
        for i in range(5):agent_retry.observe(self.row,'list_todos',{}, {'items':[]})
        self.assertEqual(self.row['status'],'running')

class SampleChecker(unittest.TestCase):
    def test_review_required_and_missing_answers_are_failures(self):
        from scripts.check_feedback_samples import check
        sample={'schema':'feedback-regression-v1','reviewed':True,'expected_terms':['18:00']}
        self.assertTrue(check(sample,'报名截止18:00')['passed'])
        self.assertFalse(check(sample,None)['passed']);self.assertFalse(check(sample,'截止19:00')['passed'])
        with self.assertRaises(ValueError):check({**sample,'reviewed':False},'18:00')

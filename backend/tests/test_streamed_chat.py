import unittest,json,asyncio
from unittest.mock import patch,AsyncMock
from backend.llm.streaming import Assembly,message_prefix
from backend.runtime_paths import account_scope
from backend import live_output

class StreamAssemblyTests(unittest.TestCase):
    def test_split_tool_json_escapes_and_reasoning_are_not_executed(self):
        a=Assembly();a.add({'choices':[{'delta':{'reasoning_content':'核对资料'}}]})
        text=json.dumps({'message':'你好\n"引用" 😀','source_ids':[]},ensure_ascii=True)
        a.add({'choices':[{'delta':{'tool_calls':[{'index':0,'id':'c1','function':{'name':'finish','arguments':''}}]}}]})
        prefixes=[]
        for character in text:
            a.add({'choices':[{'delta':{'tool_calls':[{'index':0,'function':{'arguments':character}}]}}]});prefixes.append(a.preview())
        self.assertEqual(a.preview(),'你好\n"引用" 😀');self.assertEqual(a.reasoning,'核对资料')
        with self.assertRaises(RuntimeError):a.result()
        a.add({'choices':[{'finish_reason':'tool_calls','delta':{}}],'usage':{'prompt_tokens':2,'completion_tokens':3}})
        self.assertEqual(a.result()['usage']['completion_tokens'],3)
        self.assertEqual(message_prefix('{"other":{"message":"private"},"message":"public'), 'public')
    def test_non_answer_tool_and_multiple_calls_never_preview_parameters(self):
        a=Assembly();a.add({'choices':[{'delta':{'tool_calls':[{'index':0,'function':{'name':'run_python','arguments':'{"message":"do not show code"}'}}]}}]})
        self.assertEqual(a.preview(),'')
        a.add({'choices':[{'delta':{'tool_calls':[{'index':1,'function':{'name':'finish','arguments':'{"message":"invalid parallel"}'}}]}}]})
        self.assertEqual(a.preview(),'')
    def test_live_buffers_isolate_accounts_and_keep_only_bounded_history(self):
        with account_scope('stream-alice'):
            for i in range(22):live_output.begin({'id':str(i),'calls':1})
            self.assertEqual(len(live_output.buffers),20)
            live_output.update({'id':'21','calls':1},{'reasoning':'a'*70000,'answer':'b'*70000},'')
            self.assertEqual(len(live_output.buffers['21']['reasoning']),64000)
        with account_scope('stream-bob'):self.assertFalse(live_output.buffers)

class StreamTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_and_truncated_streams_settle_unknown_without_replay(self):
        import httpx
        from backend.llm.transport import stream_model_json
        chunks='data: '+json.dumps({'choices':[{'delta':{'reasoning_content':'partial'}}]})+'\n\n'
        calls=[]
        def reply(request):calls.append(request);return httpx.Response(200,content=chunks,headers={'content-type':'text/event-stream'})
        original=httpx.AsyncClient
        with patch('backend.llm.transport.httpx.AsyncClient',side_effect=lambda **kw:original(transport=httpx.MockTransport(reply))),patch('backend.ai_governance.reserve',return_value={}),patch('backend.ai_governance.settle') as settle:
            with self.assertRaisesRegex(RuntimeError,'中断'):await stream_model_json('https://example.com/chat',headers={},json={'model':'synthetic'},timeout=3,on_delta=AsyncMock())
            self.assertEqual(len(calls),1);self.assertEqual(settle.call_args.kwargs['state'],'unknown')
    async def test_stream_preserves_usage_and_final_tool_call(self):
        import httpx
        from backend.llm.transport import stream_model_json
        chunk={'choices':[{'delta':{'tool_calls':[{'index':0,'id':'call1','function':{'name':'finish','arguments':'{"message":"done"}'}}]},'finish_reason':'tool_calls'}],'usage':{'prompt_tokens':3,'completion_tokens':5,'total_tokens':8}}
        data='data: '+json.dumps(chunk)+'\n\ndata: [DONE]\n\n';original=httpx.AsyncClient
        with patch('backend.llm.transport.httpx.AsyncClient',side_effect=lambda **kw:original(transport=httpx.MockTransport(lambda r:httpx.Response(200,content=data)))),patch('backend.ai_governance.reserve',return_value={}),patch('backend.ai_governance.settle') as settle:
            response=await stream_model_json('https://example.com/chat',headers={},json={'model':'synthetic'},timeout=3,on_delta=AsyncMock())
            self.assertEqual(response.json()['usage']['total_tokens'],8);self.assertEqual(response.json()['choices'][0]['message']['tool_calls'][0]['function']['name'],'finish')
            self.assertEqual(settle.call_count,1)

class StreamEndpointTests(unittest.TestCase):
    def test_completed_snapshot_and_cross_account_access(self):
        import tempfile
        from pathlib import Path
        from fastapi.testclient import TestClient
        from backend.main import app
        from backend.job_agent import TaskStore
        with tempfile.TemporaryDirectory() as folder,patch('backend.runtime_paths.ROOT_DATA_DIR',Path(folder)),patch('backend.accounts.ROOT_DATA_DIR',Path(folder)):
            client=TestClient(app)
            registered=client.post('/api/auth/register',json={'username':'StreamAlice','password':'synthetic-password'})
            identity=registered.json()['account']['id']
            task_id='c'*32
            with account_scope(identity):
                TaskStore().save({'id':task_id,'kind':'conversation','status':'completed','input':{'text':'synthetic'},'reply':'final answer','reasoning':'provider reasoning'})
            result=client.get('/api/conversation-agent/tasks/'+task_id+'/stream')
            self.assertEqual(result.status_code,200,result.text)
            value=json.loads(result.text.split('data: ',1)[1].strip())
            self.assertTrue(value['final']);self.assertEqual(value['answer'],'final answer');self.assertEqual(value['reasoning'],'provider reasoning')
            client.post('/api/auth/register',json={'username':'StreamBob','password':'synthetic-password'})
            self.assertEqual(client.get('/api/conversation-agent/tasks/'+task_id+'/stream').status_code,404)
            client.close()

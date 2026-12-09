"""LAN collaboration security and concurrency checks, using synthetic data only."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch, AsyncMock

from fastapi import HTTPException
from fastapi.testclient import TestClient
from backend.main import app
from backend import accounts, collaboration as teams, server_mode, server_sessions
from backend.runtime_paths import account_scope
from backend import conversation_agent as agent
from backend.api import conversation_agent as agent_api
REAL_AUTH_ATTEMPT = server_mode.auth_attempt


class TeamTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.patches = [patch.dict(os.environ, {'PM_SERVER_MODE':'1', 'PM_SERVER_ORIGINS':'https://team.test'}),
                        patch('backend.runtime_paths.ROOT_DATA_DIR', self.root),
                        patch('backend.accounts.ROOT_DATA_DIR', self.root),
                        patch('backend.diagnostics.ROOT_DATA_DIR', self.root),
                        patch.object(app.state, 'allow_legacy_test_access', False),
                        patch('backend.server_mode.auth_attempt')]
        for p in self.patches: p.start()
        self.a, self.b, self.e = [TestClient(app, base_url='https://team.test') for _ in range(3)]
        self.ids = []
        for client, name in zip((self.a, self.b, self.e), ('Alice', 'Bob', 'Eve')):
            r=client.post('/api/auth/register', json={'username':name,'password':'synthetic-password-123'})
            self.assertEqual(r.status_code,200,r.text)
            self.ids.append(r.json()['account']['id'])
        result=self.a.post('/api/teams/organizations',json={'name':'Radar research'}).json()
        self.org, self.space=result['id'], result['space_id']

    def tearDown(self):
        for client in (self.a, self.b, self.e): client.close()
        for p in reversed(self.patches): p.stop()
        self.tmp.cleanup()

    def join(self, client=None, role='viewer'):
        invite=self.a.post(f'/api/teams/organizations/{self.org}/invites',json={'role':role})
        self.assertEqual(invite.status_code,200,invite.text)
        r=(client or self.b).post('/api/teams/join',json={'token':invite.json()['token']})
        self.assertEqual(r.status_code,200,r.text)
        return invite.json()['token']

    def publish(self, client=None, body='合成孔径雷达目标识别采用深度学习模型，实验采用南京数据集。'):
        r=(client or self.a).post(f'/api/teams/spaces/{self.space}/documents',json={'title':'雷达研究','body':body})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()

    def test_independent_browser_sessions_and_logout(self):
        tokens=[c.cookies.get(accounts.COOKIE) for c in (self.a,self.b,self.e)]
        self.assertEqual(len(set(tokens)),3)
        for c,i in zip((self.a,self.b,self.e),self.ids):
            self.assertEqual(c.get('/api/auth/session').json()['account']['id'],i)
        same=TestClient(app,base_url='https://team.test')
        try:
            r=same.post('/api/auth/login',json={'username':'Alice','password':'synthetic-password-123'})
            self.assertIn('Secure',r.headers['set-cookie'])
            self.assertIn('HttpOnly',r.headers['set-cookie'])
            self.a.post('/api/auth/logout')
            self.assertFalse(self.a.get('/api/auth/session').json()['authenticated'])
            self.assertTrue(same.get('/api/auth/session').json()['authenticated'])
            self.assertTrue(self.b.get('/api/auth/session').json()['authenticated'])
            same.cookies.clear()
            self.assertFalse(same.get('/api/auth/session').json()['authenticated'])
        finally: same.close()
        self.assertFalse((self.root/'local-session.json').exists())
        raw=(self.root/'sessions.sqlite3').read_bytes()
        for token in tokens: self.assertNotIn(token.encode(),raw)

    def test_session_expiry_and_account_enumeration(self):
        own=self.b.get('/api/auth/accounts').json()['accounts']
        self.assertEqual([a['id'] for a in own],[self.ids[1]])
        with server_sessions.connection() as db:
            db.execute('UPDATE sessions SET expires=0 WHERE account_id=?',(self.ids[1],))
        self.assertEqual(self.b.get('/api/teams').status_code,401)
        self.assertTrue(self.a.get('/api/auth/session').json()['authenticated'])

    def test_origin_host_https_and_local_administration_blocked(self):
        for headers in ({'Origin':'https://evil.test'},{'Host':'evil.test'}):
            self.assertIn(self.a.post('/api/teams/organizations',headers=headers,json={'name':'Denied'}).status_code,(400,403))
        self.assertEqual(self.a.get('http://team.test/health').status_code,400)
        for path in ('/api/desktop/startup','/api/legacy/status','/api/backup/legacy/sources'):
            self.assertEqual(self.a.get(path).status_code,403)
        self.assertEqual(self.a.post('/api/conversation-agent/tool-directories',json={'allowed_directories':[]}).status_code,403)
        self.assertEqual(self.a.post('/api/teams/organizations',headers={'Origin':'https://team.test'},json={'name':'Allowed'}).status_code,201)

    def test_cross_organization_and_direct_object_access(self):
        doc=self.publish()
        for path in (f'/api/teams/documents/{doc["id"]}',f'/api/teams/spaces/{self.space}/documents',f'/api/teams/spaces/{self.space}/search?q=雷达',f'/api/teams/organizations/{self.org}/members',f'/api/teams/organizations/{self.org}/audit'):
            self.assertEqual(self.e.get(path).status_code,404,path)
        self.assertEqual(self.e.put('/api/teams/documents/'+doc['id'],json={'title':'stolen','body':'x','version':1}).status_code,404)
        self.assertEqual(self.e.get('/api/teams').json()['organizations'],[])

    def test_roles_viewer_cannot_mutate_or_invite(self):
        self.join()
        doc=self.publish()
        self.assertEqual(self.b.get('/api/teams/documents/'+doc['id']).status_code,200)
        self.assertEqual(self.b.get(f'/api/teams/spaces/{self.space}/search?q=深度学习').json()['results'][0]['id'],doc['id'])
        self.assertEqual(self.b.post(f'/api/teams/spaces/{self.space}/documents',json={'title':'no','body':'no'}).status_code,403)
        self.assertEqual(self.b.delete(f'/api/teams/documents/{doc["id"]}?version=1').status_code,403)
        self.assertEqual(self.b.post(f'/api/teams/organizations/{self.org}/invites',json={'role':'viewer'}).status_code,403)
        self.assertEqual(self.b.get(f'/api/teams/organizations/{self.org}/audit').status_code,403)

    def test_editor_updates_conflict_and_removal_preserves_team_content(self):
        self.join(role='editor')
        doc=self.publish(self.b)
        path='/api/teams/documents/'+doc['id']
        edited=self.a.put(path,json={'title':'updated','body':'new body','version':1})
        self.assertEqual(edited.status_code,200)
        self.assertEqual(edited.json()['version'],2)
        self.assertEqual(self.b.put(path,json={'title':'stale','body':'lost change','version':1}).status_code,409)
        self.assertEqual(self.b.delete(path+'?version=1').status_code,409)
        self.assertEqual(self.a.delete(f'/api/teams/organizations/{self.org}/members/{self.ids[1]}').status_code,200)
        self.assertEqual(self.b.get(path).status_code,404)
        self.assertEqual(self.b.get(f'/api/teams/spaces/{self.space}/search?q=new').status_code,404)
        self.assertEqual(self.a.get(path).json()['body'],'new body')
        self.assertEqual(self.a.get(path).json()['author'],self.ids[1])

    def test_invitation_is_single_use_expiring_and_revocable(self):
        token=self.join()
        self.assertEqual(self.e.post('/api/teams/join',json={'token':token}).status_code,404)
        token=self.a.post(f'/api/teams/organizations/{self.org}/invites',json={'role':'editor'}).json()['token']
        with teams.transaction() as db:
            db.execute('UPDATE invites SET expires=0')
        self.assertEqual(self.e.post('/api/teams/join',json={'token':token}).status_code,404)
        token=self.a.post(f'/api/teams/organizations/{self.org}/invites',json={'role':'editor'}).json()['token']
        self.a.delete(f'/api/teams/organizations/{self.org}/invites')
        self.assertEqual(self.e.post('/api/teams/join',json={'token':token}).status_code,404)
        self.assertNotIn(token.encode(),(self.root/'teams.sqlite3').read_bytes())

    def test_admin_cannot_escalate_and_ownership_transfer_is_atomic(self):
        self.join(role='admin')
        base=f'/api/teams/organizations/{self.org}'
        self.assertEqual(self.b.post(base+'/invites',json={'role':'admin'}).status_code,403)
        self.assertEqual(self.b.delete(base+'/members/'+self.ids[0]).status_code,403)
        self.assertEqual(self.a.delete(base+'/members/'+self.ids[0]).status_code,403)
        self.assertEqual(self.a.post(base+'/transfer',json={'account':self.ids[2]}).status_code,422)
        self.assertEqual(self.a.post(base+'/transfer',json={'account':self.ids[1]}).status_code,200)
        result=self.b.get(base+'/members').json()['members']
        self.assertEqual(sum(m['role']=='owner' for m in result),1)
        self.assertEqual(next(m['role'] for m in result if m['account']==self.ids[1]),'owner')

    def test_removed_or_demoted_inviter_cannot_leave_privileged_invites(self):
        self.join(role='admin')
        base=f'/api/teams/organizations/{self.org}'
        token=self.b.post(base+'/invites',json={'role':'editor'}).json()['token']
        self.a.patch(base+'/members/'+self.ids[1],json={'role':'viewer'})
        self.assertEqual(self.e.post('/api/teams/join',json={'token':token}).status_code,404)

    def test_file_download_checks_live_membership_and_bytes(self):
        self.join()
        raw='南京雷达试验数据：精确率 0.92'.encode()
        r=self.a.post(f'/api/teams/spaces/{self.space}/upload',files={'file':('../实验.txt',raw)})
        self.assertEqual(r.status_code,201,r.text)
        doc=self.a.get('/api/teams/documents/'+r.json()['id']).json()
        file=doc['files'][0]
        path='/api/teams/files/'+file['id']+'/download'
        self.assertEqual(self.e.get(path).status_code,404)
        download=self.b.get(path)
        self.assertEqual(download.content,raw)
        self.assertEqual(file['sha256'],hashlib.sha256(raw).hexdigest())
        self.assertIn('attachment;',download.headers['content-disposition'])
        self.assertEqual(download.headers['cache-control'],'no-store')
        self.a.delete(f'/api/teams/organizations/{self.org}/members/{self.ids[1]}')
        self.assertEqual(self.b.get(path).status_code,404)

    def test_search_scopes_ranking_and_index_replacement(self):
        self.publish(body='一次无关的旅行记录')
        exact=self.publish(body='AIGC innovation 雷达成像目标特性分析')
        self.join()
        result=self.b.get(f'/api/teams/spaces/{self.space}/search?q=雷达成像&k=1').json()['results']
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['id'],exact['id'])
        self.a.put('/api/teams/documents/'+exact['id'],json={'title':'new','body':'completely different','version':1})
        self.assertEqual(self.b.get(f'/api/teams/spaces/{self.space}/search?q=AIGC').json()['results'],[])
        self.a.delete('/api/teams/documents/'+exact['id']+'?version=2')
        self.assertEqual(self.b.get(f'/api/teams/spaces/{self.space}/search?q=different').json()['results'],[])
        self.assertEqual(self.b.get(f'/api/teams/spaces/{self.space}/search?q=%22%20OR%20%2A').status_code,200)

    def test_audit_records_actions_but_not_secrets_or_document_body(self):
        self.join(role='editor')
        doc=self.publish(self.b,body='SYNTHETIC-PRIVATE-DOCUMENT-BODY')
        self.b.get('/api/teams/documents/'+doc['id'])
        r=self.a.get(f'/api/teams/organizations/{self.org}/audit')
        self.assertEqual(r.status_code,200)
        self.assertIn('document.publish',r.text)
        self.assertNotIn('SYNTHETIC-PRIVATE-DOCUMENT-BODY',r.text)
        self.assertNotIn('synthetic-password',r.text)
        seq=r.json()['events'][-1]['seq']
        older=self.a.get(f'/api/teams/organizations/{self.org}/audit?before={seq}').json()['events']
        self.assertTrue(all(e['seq']<seq for e in older))

    def test_private_data_and_skill_isolation(self):
        self.a.post('/api/memory/entry',json={'text':'Alice-only memory','category':'project'})
        self.assertEqual(self.b.get('/api/memory/entries').json(),[])
        self.assertEqual(self.a.get(f'/api/teams/spaces/{self.space}/documents').json()['documents'],[])
        with account_scope(self.ids[0]):
            from backend import skills
            path=skills.root()
        with account_scope(self.ids[1]):
            self.assertNotEqual(path,skills.root())
            self.assertTrue(str(skills.root()).startswith(str(self.root)))
        entries=self.a.get('/api/memory/entries').json()
        shared=self.a.post(f'/api/teams/spaces/{self.space}/share-memory',json={'memory_id':entries[0]['id']})
        self.assertEqual(shared.status_code,201,shared.text)
        self.assertEqual(shared.json()['body'],'Alice-only memory')
        self.assertEqual(self.b.post(f'/api/teams/spaces/{self.space}/share-memory',json={'memory_id':entries[0]['id']}).status_code,404)

    def test_server_filesystem_and_code_blocked_even_on_forged_dispatch(self):
        with account_scope(self.ids[0]):
            task={'id':'a'*32,'input':{}}
            for name in ('run_python','run_powershell','run_script','read_file','list_files','write_file'):
                with self.assertRaises(HTTPException):
                    asyncio.run(agent.TOOLS.dispatch(task,name,{}))
            self.assertEqual(agent.general_tools.grants()['project_directory'],'')
            self.assertNotIn('run_script',[x['function']['name'] for x in agent.native_tools(task)])
            from backend.skills import root
            self.assertTrue(root().is_relative_to(self.root))
        for url in ('http://127.0.0.1:8000','https://192.168.1.1','https://api.deepseek.com.evil.test/v1'):
            with self.assertRaises(ValueError): server_mode.model_url(url)
        server_mode.model_url('https://api.deepseek.com/v1/chat/completions')

    def test_team_agent_scope_evidence_and_revoked_task_access(self):
        self.join()
        self.publish()
        task={'id':'b'*32,'input':{'team_space':self.space},'sources':{}}
        with account_scope(self.ids[1]):
            result=asyncio.run(agent.TOOLS.dispatch(task,'search_team',{'query':'雷达'}))
            self.assertTrue(result['results'])
            self.assertTrue(task['memory_sources'])
            self.assertTrue(all(k.startswith('team:') for k in task['memory_sources']))
            for name in ('search_memory','write_memory','remember_fact','web_search','create_document'):
                with self.assertRaises(HTTPException): asyncio.run(agent.TOOLS.dispatch(task,name,{}))
            with patch.object(agent.working_memory,'write',new_callable=AsyncMock) as write:
                asyncio.run(agent.remember_message(task,'assistant','team fact'))
                write.assert_not_called()
            self.assertEqual({t['function']['name'] for t in agent.native_tools(task)},server_mode.TEAM_TOOLS)
        self.a.delete(f'/api/teams/organizations/{self.org}/members/{self.ids[1]}')
        with account_scope(self.ids[1]):
            with self.assertRaises(HTTPException): server_mode.task_access(task)
            with self.assertRaises(HTTPException): asyncio.run(agent.TOOLS.dispatch(task,'search_team',{'query':'雷达'}))
            with patch.object(agent_api.jobs,'TaskStore') as store:
                store.return_value.get.return_value=task|{'kind':'conversation'}
                with self.assertRaises(HTTPException): agent_api.get_task(task['id'])

    def test_concurrent_updates_do_not_silently_overwrite(self):
        self.join(role='editor')
        doc=self.publish()
        def change(identity):
            with account_scope(identity):
                try:
                    teams.save_document(self.space,'Concurrent','writer '+identity,doc['id'],1)
                    return 200
                except HTTPException as e: return e.status_code
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(change,self.ids[:2]))
        self.assertEqual(sorted(results),[200,409])
        self.assertEqual(self.a.get('/api/teams/documents/'+doc['id']).json()['version'],2)

    def test_team_agent_runs_search_and_cited_reply_without_personal_context(self):
        self.join()
        doc=self.publish()
        source='team:'+self.space+':'+doc['id']
        decisions=[json.dumps({'tool':'search_team','reason':'检索共享资料','arguments':{'query':'南京'}}),
                   json.dumps({'tool':'read_team_document','reason':'核对原文','arguments':{'item_id':doc['id']}}),
                   json.dumps({'tool':'finish','reason':'已找到共享来源','message':'实验采用南京数据集。',
                               'arguments':{'source_ids':[source]}})]
        with account_scope(self.ids[1]), patch.object(agent,'launch'), patch.object(agent.llm_client,'chat',new_callable=AsyncMock,side_effect=decisions) as model:
            task=asyncio.run(agent.create({'text':'实验用的什么数据集？','team_space':self.space}))
            store=agent.jobs.TaskStore()
            task['status']='running'
            store.save(task)
            asyncio.run(agent.run(store,task['id']))
            result=store.get(task['id'])
            self.assertEqual(result['status'],'completed',result.get('error'))
            self.assertEqual(result['reply'],'实验采用南京数据集。')
            self.assertIn(source,result['memory_sources'])
            for call in model.call_args_list:
                self.assertEqual({t['function']['name'] for t in call.kwargs['tools']},server_mode.TEAM_TOOLS)
                self.assertEqual(call.args[0][0]['content'],agent.TEAM_ANSWER_PROMPT)
            first=json.loads(model.call_args_list[0].args[0][1]['content'])
            self.assertEqual(first['memory_categories'],[])
            self.assertEqual(first['recent_task_results'],[])

    def test_invalid_file_and_document_inputs(self):
        self.assertEqual(self.a.post(f'/api/teams/spaces/{self.space}/upload',files={'file':('bad.exe',b'bad')}).status_code,422)
        self.assertEqual(self.a.post(f'/api/teams/spaces/{self.space}/upload',files={'file':('bad.docx',b'bad')}).status_code,422)
        for body in ('','   '):
            self.assertEqual(self.a.post(f'/api/teams/spaces/{self.space}/documents',json={'title':'x','body':body}).status_code,422)

    def test_team_tasks_are_excluded_from_portable_personal_backups(self):
        from backend.job_agent import TaskStore
        from backend.api.backup import _export_entries
        with account_scope(self.ids[0]):
            store=TaskStore()
            store.save({'id':'d'*32,'created_at':'2026-11-20','kind':'conversation','input':{'team_space':self.space},'reply':'TEAM-ONLY-FACT'})
            store.save({'id':'e'*32,'created_at':'2026-11-20','kind':'conversation','input':{'text':'personal'},'reply':'PERSONAL-FACT'})
            rows=dict(_export_entries(['agents'],''))
            content=json.loads(rows['agents/tasks.json'])
            self.assertEqual([r['id'] for r in content],['e'*32])

    def test_pptx_upload_extracts_slide_text_without_executing_content(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            z.writestr('ppt/slides/slide1.xml','<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:t>雷达目标分析</a:t></p:sld>')
        r=self.a.post(f'/api/teams/spaces/{self.space}/upload',files={'file':('research.pptx',buf.getvalue())})
        self.assertEqual(r.status_code,201,r.text)
        self.assertIn('雷达目标分析',r.json()['body'])

    def test_server_password_minimum_and_login_rate_boundary(self):
        self.assertEqual(self.e.post('/api/auth/register',json={'username':'weak','password':'123456'}).status_code,400)
        from starlette.requests import Request
        request=Request({'type':'http','client':('192.168.1.99',4000)})
        with patch('backend.server_mode._attempts',{}):
            for _ in range(30): REAL_AUTH_ATTEMPT(request)
            with self.assertRaises(HTTPException) as caught: REAL_AUTH_ATTEMPT(request)
            self.assertEqual(caught.exception.status_code,429)


if __name__ == '__main__': unittest.main()

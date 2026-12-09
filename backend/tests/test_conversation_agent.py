"""Conversation tool checkpoints, approvals, scripts and reuse of existing generators."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from backend import conversation_agent as agent, job_agent as jobs, skills
from backend.api import conversation_agent as api, resume, ppt
from backend.main import app
from backend.runtime_paths import account_scope
from backend.tests.test_job_agent import task as job_task


def task(permission='approval'):
    row=job_task(uuid4().hex)
    row.update(kind='conversation',input=agent.AgentInput(text='合成验证',permission=permission).model_dump(),sources={},
        messages=[{'role':'user','content':'合成验证'}],observations=[],pending=None,draft=None,skill_info=None,files=[],reply='',ppt_id=None)
    return row


def decision(tool,arguments=None,message=''):
    return json.dumps({'tool':tool,'arguments':arguments or {},'reason':'合成验证','message':message},ensure_ascii=False)


class ExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patches=[patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),
                      patch.dict(os.environ,{'PM_SKILLS_DIR':str(self.root/'skills')})]
        for p in self.patches:p.start()
        self.scope=account_scope('conversation-'+uuid4().hex);self.scope.__enter__()
    def tearDown(self):
        self.scope.__exit__(None,None,None)
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    async def run_outputs(self,row,outputs,approved=None):
        store=jobs.TaskStore();store.save(row)
        with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=outputs)) as model:
            await agent.run(store,row['id'],approved)
        return store.get(row['id']),model

    async def test_read_then_finish_and_conversational_history(self):
        row=task(); source=SimpleNamespace(id='source',category='other',metadata={},text='接口项目的真实说明',event_time='')
        with patch.object(agent.semantic_memory,'read',AsyncMock(return_value=[source])):
            row,model=await self.run_outputs(row,[decision('search_memory',{'query':'接口'}),decision('finish',message='已找到接口资料')])
        self.assertEqual(row['status'],'completed');self.assertIn('source',row['sources'])
        context=json.loads(model.call_args.args[0][-1]['content']);self.assertEqual(context['observations'][0]['tool'],'search_memory')
        with patch.object(agent,'launch'):
            child=await agent.create({'text':'继续整理'})
        self.assertIn('已找到接口资料',[m['content'] for m in child['messages']])
        self.assertEqual(child['recent_task_results'][0]['task_id'],row['id'])
        await agent.working_memory.clear()
        with patch.object(agent,'launch'):
            fresh=await agent.create({'text':'全新对话'})
        self.assertEqual(fresh['recent_task_results'],[])
        self.assertEqual(len(fresh['messages']),1)

    async def test_mutation_requires_approval_even_with_full_parameter(self):
        row,_=await self.run_outputs(task(),[decision('create_todo',{'title':'验证审批'})])
        self.assertEqual(row['status'],'waiting_approval');self.assertEqual(agent.todo_store.list('all'),[])
        approved=row['pending'];row['status']='running'
        row,_=await self.run_outputs(row,[decision('finish',message='已创建')],approved)
        self.assertEqual(len(agent.todo_store.list('all')),1);self.assertIsNone(row['pending'])
        row,_=await self.run_outputs(task('full'),[decision('create_todo',{'title':'完全访问'}),decision('finish',message='已创建')])
        self.assertEqual(row['status'],'waiting_approval');self.assertEqual(len(agent.todo_store.list('all')),1)

    async def test_explicit_attachment_tools_use_canonical_local_files(self):
        from backend.api.attachments import save_upload
        metadata=save_upload('project.txt','text/plain',b'synthetic source');metadata['path']='../../foreign'
        row=task();row['input']['attachments']=[metadata]
        args=agent.validate_decision(row,agent.Decision(tool='create_todo',reason='test',arguments={'title':'attached','attach_current_files':True}))
        result=await agent.execute(row,'create_todo',args)
        attachment=agent.todo_store.get(result['todo_id']).attachments[0]
        self.assertTrue(attachment.path.startswith('attachments/'));self.assertNotIn('foreign',attachment.path)
        args=agent.validate_decision(row,agent.Decision(tool='write_memory',reason='test',arguments={'text':'用户明确提供的项目资料','attach_current_files':True}))
        with patch.object(agent.semantic_memory,'write',AsyncMock(side_effect=lambda item:item)) as write:
            await agent.execute(row,'write_memory',args)
        self.assertEqual(write.call_args.args[0].attachments[0].path,attachment.path)

    async def test_resume_always_confirm_then_save_and_real_docx(self):
        draft={'personalInfo':{},'projects':[{'projectName':'合成项目'}],'skills':[]}
        with patch('backend.resume_roles.create_plan',AsyncMock(return_value={'id':'synthetic-plan','candidates':[]})):
            row,_=await self.run_outputs(task('full'),[decision('prepare_resume',{'title':'测试工程师','jd':'合成测试岗位要求'})])
            self.assertEqual(row['pending']['tool'],'prepare_resume')
            pending=row['pending'];row['status']='running'
            row,_=await self.run_outputs(row,[],pending)
        self.assertEqual(row['status'],'waiting_approval');rid='r-chat-'+row['id']
        self.assertFalse(resume._resume_file(rid).exists());pending=row['pending'];row['status']='running'
        row['draft']['selection']={'selected_ids':[]}
        with patch('backend.resume_roles.generate_plan',AsyncMock(return_value=draft)):
            row,_=await self.run_outputs(row,[decision('export_resume',{'resume_id':rid}),decision('finish',message='已导出')],pending)
        self.assertEqual(row['pending']['tool'],'export_resume');pending=row['pending'];row['status']='running'
        row,_=await self.run_outputs(row,[decision('finish',message='已导出')],pending)
        self.assertEqual(row['status'],'completed');self.assertTrue(resume._resume_file(rid).exists())
        self.assertTrue((agent.artifact_dir(row)/'resume.docx').read_bytes().startswith(b'PK'))

    async def test_ppt_outline_gate_and_existing_generation_adapter(self):
        draft={'outline_id':'outline-test','outline':{'scenario':'progress','title':'合成汇报','slides':[{'title':'接口测试'}]}}
        with patch.object(ppt,'make_outline',AsyncMock(return_value=draft)) as outline:
            row,_=await self.run_outputs(task('full'),[decision('prepare_ppt',{'title':'合成汇报'})])
            pending=row['pending'];row['status']='running'
            row,_=await self.run_outputs(row,[],pending)
        self.assertEqual(row['status'],'waiting_approval');self.assertEqual(outline.call_args.args[0].scenario,'progress')
        async def generate(request):
            import zipfile
            directory=ppt._ppt_root()/'presentation-test';directory.mkdir(parents=True,exist_ok=True)
            with zipfile.ZipFile(directory/'deck.pptx','w') as deck:
                deck.writestr('[Content_Types].xml','<Types><Override PartName="/ppt/presentation.xml"/></Types>')
                deck.writestr('_rels/.rels','<Relationships><Relationship Type="office/officeDocument" Target="ppt/presentation.xml"/></Relationships>')
                deck.writestr('ppt/presentation.xml','<presentation/>')
                deck.writestr('ppt/slides/slide1.xml','<slide xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:t>接口测试</a:t></slide>')
            async def child():await asyncio.sleep(.01)
            runner=asyncio.create_task(child());ppt._BACKGROUND_TASKS.add(runner);runner.add_done_callback(ppt._BACKGROUND_TASKS.discard)
            ppt._GENERATION_TASKS['presentation-test']=runner
            runner.add_done_callback(lambda done:ppt._GENERATION_TASKS.pop('presentation-test',None))
            return {'id':'presentation-test'}
        pending=row['pending'];row['status']='running'
        with patch.object(ppt,'generate',generate),patch.object(ppt,'status',AsyncMock(return_value={'done':True,'error':None})):
            row,_=await self.run_outputs(row,[decision('finish',message='已生成')],pending)
        self.assertEqual(row['status'],'completed');self.assertIn('deck.pptx',row['observations'][-1]['result']['download'])

    async def test_cancel_ppt_owns_exact_generation_task(self):
        row=task();row['draft']={'outline_id':'outline','outline':{'scenario':'progress'}}
        identity=uuid4().hex;directory=ppt._ppt_root()/identity;directory.mkdir(parents=True)
        ppt._atomic_write_json(directory/'meta.json',{'status':'running'})
        other=asyncio.create_task(asyncio.sleep(60));ppt._BACKGROUND_TASKS.add(other)
        child=None
        async def generate(request):
            nonlocal child
            child=asyncio.create_task(asyncio.sleep(60));ppt._GENERATION_TASKS[identity]=child
            return {'id':identity}
        try:
            with patch.object(ppt,'generate',generate):
                runner=asyncio.create_task(agent.execute(row,'generate_ppt',{}));await asyncio.sleep(.05);runner.cancel()
                with self.assertRaises(asyncio.CancelledError):await runner
            self.assertTrue(child.cancelled());self.assertFalse(other.cancelled())
            self.assertEqual((await ppt.status(identity))['stage'],'cancelled')
            self.assertEqual(ppt._read_json(directory/'meta.json')['status'],'cancelled')
        finally:
            ppt._GENERATION_TASKS.pop(identity,None);ppt._BACKGROUND_TASKS.discard(other);other.cancel()
            try:await other
            except asyncio.CancelledError:pass

    async def test_real_python_script_frozen_package_and_output(self):
        skills.install('demo',{'SKILL.md':b'# demo','scripts/run.py':b'from pathlib import Path\nPath("result.txt").write_text("synthetic")\nprint("finished")'})
        row=task();row['input']['skill']='demo';row['skill_info']=skills.snapshot('demo',agent.snapshot_dir(row))
        row,_=await self.run_outputs(row,[decision('run_script',{'path':'scripts/run.py'})])
        self.assertEqual(row['status'],'waiting_approval')
        self.assertEqual(list((agent.artifact_dir(row)/'workspace').iterdir()), [])
        skills.install('demo',{'SKILL.md':b'# modified','scripts/run.py':b'raise RuntimeError("wrong version")'},replace=True)
        row['status']='running';pending=row['pending']
        row,_=await self.run_outputs(row,[decision('finish',message='已执行')],pending)
        self.assertEqual(row['status'],'completed');result=row['observations'][-1]['result']
        self.assertEqual(result['exit_code'],0);self.assertIn('finished',result['output'])
        self.assertEqual(row['script_files'],['result.txt'])
        (agent.snapshot_dir(row)/'scripts'/'run.py').write_text('print("tampered")')
        with self.assertRaises(ValueError):await agent.execute(row,'run_script',pending['arguments'])

    async def test_no_selected_skill_and_traversal_block_scripts(self):
        for path in ('scripts/run.py','../escape.py'):
            with self.assertRaises(ValueError):agent.validate_decision(task(),agent.Decision(tool='run_script',reason='test',arguments={'path':path}))
        row=task();row['input']['skill']='demo'
        with self.assertRaises(ValueError):agent.validate_decision(row,agent.Decision(tool='read_skill_file',reason='test',arguments={'path':'../escape'}))

    async def test_timeout_and_cancel_terminate_owned_script(self):
        skills.install('slow',{'SKILL.md':b'# slow','run.py':b'import time\ntime.sleep(60)'})
        row=task();row['input']['skill']='slow';row['skill_info']=skills.snapshot('slow',agent.snapshot_dir(row))
        with self.assertRaises(ValueError):await agent.run_script(row,{'path':'run.py','args':[],'timeout':1})
        runner=asyncio.create_task(agent.run_script(row,{'path':'run.py','args':[],'timeout':30}))
        await asyncio.sleep(.2);runner.cancel()
        with self.assertRaises(asyncio.CancelledError):await runner

    async def test_recovery_forces_approval_and_drops_pending_execution(self):
        row=task('full');row.update(status='waiting_approval',pending={'tool':'run_script','arguments':{'path':'run.py'}},
            draft={'kind':'resume'},skill_info={'instructions':'untrusted'},script_files=['result.txt'])
        restored=jobs.prepare_restore([row])[0]
        self.assertEqual(restored['status'],'interrupted');self.assertEqual(restored['input']['permission'],'approval')
        self.assertIsNone(restored['pending']);self.assertIsNone(restored['skill_info']);self.assertEqual(restored['script_files'],[])

    async def test_invalid_decision_repair_and_network_errors_are_safe(self):
        row,model=await self.run_outputs(task(),[decision('create_todo',{}),decision('finish',message='请补充待办名称')])
        self.assertEqual(row['status'],'completed');self.assertEqual(row['observations'][0]['tool'],'validation')
        import httpx
        row,_=await self.run_outputs(task(),[httpx.ConnectError('secret-do-not-echo')])
        self.assertEqual(row['status'],'failed');self.assertNotIn('secret-do-not-echo',json.dumps(row))

    async def test_account_busy_does_not_save_user_message_or_new_task(self):
        store=jobs.TaskStore();active=asyncio.create_task(asyncio.sleep(60));key=jobs.task_key(store,'active');jobs.ACTIVE[key]=active
        try:
            with patch.object(agent.working_memory,'write',AsyncMock()) as write:
                with self.assertRaises(ValueError):await agent.create({'text':'blocked'})
                write.assert_not_called()
        finally:
            jobs.ACTIVE.pop(key,None);active.cancel()
            try:await active
            except asyncio.CancelledError:pass

    async def test_job_and_interview_tools_really_run_child_planners(self):
        from backend.tests.test_job_agent import JD,decision as job_decision
        from backend.tests.test_interview_agent import decision as interview_decision
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=job_decision('request_input',question='请补充项目经历？'))):
            result=await agent.execute(task(),'start_job',{'title':'后端工程师','jd':JD})
        self.assertEqual(result['status'],'waiting_input')
        child=jobs.TaskStore().get(result['job_task_id']);self.assertEqual(child['calls'],1)
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=interview_decision('ask_question',question='如何验证接口？',topic='接口测试'))):
            result=await agent.execute(task(),'start_interview',{'title':'后端工程师','jd':JD,'rounds':3})
        self.assertEqual(result['status'],'waiting_input')
        child=jobs.TaskStore().get(result['interview_task_id']);self.assertEqual(len(child['turns']),1)
        self.assertEqual(jobs.ACTIVE,{})

    async def test_other_supported_script_runtimes(self):
        import shutil
        scripts={'SKILL.md':b'# scripts','run.js':b'console.log("node-finished")',
                 'run.ps1':b'Write-Output "powershell-finished"'}
        skills.install('runtimes',scripts);row=task();row['input']['skill']='runtimes'
        row['skill_info']=skills.snapshot('runtimes',agent.snapshot_dir(row))
        for name,engine in [('run.js','node'),('run.ps1','powershell')]:
            if not shutil.which(engine):continue
            result=await agent.execute(row,'run_script',{'path':name,'args':[],'timeout':15})
            self.assertEqual(result['exit_code'],0);self.assertIn('finished',result['output'])


class EndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patches=[patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),patch('backend.accounts.ROOT_DATA_DIR',self.root),
            patch.dict(os.environ,{'PM_SKILLS_DIR':str(self.root/'skills')}),patch.object(app.state,'allow_legacy_test_access',False)]
        for p in self.patches:p.start()
        self.client=TestClient(app);self.client.__enter__()
    def tearDown(self):
        self.client.__exit__(None,None,None)
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def register(self,name):
        r=self.client.post('/api/auth/register',json={'username':name,'password':'synthetic-password'})
        self.assertEqual(r.status_code,200);return r.json()['account']['id']
    def seed(self,account,row):
        with account_scope(account):jobs.TaskStore().save(row)
        return '/api/conversation-agent/tasks/'+row['id']

    def test_auth_type_and_account_isolation(self):
        self.assertEqual(self.client.get('/api/conversation-agent/tasks').status_code,401)
        alice=self.register('ConversationAlice');row=task();base=self.seed(alice,row)
        self.assertEqual(len(self.client.get('/api/conversation-agent/tasks').json()['tasks']),1)
        self.assertEqual(self.client.get('/api/job-agent/tasks/'+row['id']).status_code,404)
        self.assertEqual(self.client.get('/api/interview-agent/tasks/'+row['id']).status_code,404)
        self.register('ConversationBob');self.assertEqual(self.client.get(base).status_code,404)

    def test_reject_does_not_execute_and_duplicate_approval_fails(self):
        account=self.register('ConversationReject');row=task();row.update(status='waiting_approval',pending={'tool':'create_todo','arguments':{'title':'test'},'reason':'test'})
        base=self.seed(account,row)
        with patch.object(agent,'launch') as launch:
            self.assertEqual(self.client.post(base+'/approve',json={'approve':False}).json()['status'],'paused')
            launch.assert_not_called()
            self.assertEqual(self.client.post(base+'/approve',json={'approve':True}).status_code,409)
        with account_scope(account):self.assertEqual(agent.todo_store.list('all'),[])

    def test_resume_edit_validation_and_approved_exact_payload(self):
        account=self.register('ConversationDraft');row=task();row.update(status='waiting_approval',pending={'tool':'commit_resume','arguments':{},'reason':'test'},
            draft={'kind':'resume','name':'draft','state':{'personalInfo':{}}})
        base=self.seed(account,row)
        with patch.object(agent,'launch') as launch:
            self.assertEqual(self.client.post(base+'/approve',json={'approve':True,'draft':{'state':{'projects':'wrong'}}}).status_code,400)
            launch.assert_not_called()
            self.assertEqual(self.client.post(base+'/approve',json={'approve':True,'draft':{'state':{'personalInfo':{'name':'Edited'}}}}).status_code,202)
            self.assertEqual(launch.call_args.args[1]['draft']['state']['personalInfo']['name'],'Edited')

    def test_download_allowlist_and_cross_account(self):
        alice=self.register('ConversationFiles');row=task();row.update(status='completed',files=['resume.docx'],script_files=['result.txt'])
        base=self.seed(alice,row)
        with account_scope(alice):
            folder=agent.artifact_dir(row);folder.mkdir(parents=True);(folder/'resume.docx').write_bytes(b'PK-test')
            (folder/'workspace').mkdir();(folder/'workspace'/'result.txt').write_text('synthetic')
        self.assertEqual(self.client.get(base+'/files/resume.docx').content,b'PK-test')
        self.assertEqual(self.client.get(base+'/outputs/result.txt').content,b'synthetic')
        self.assertEqual(self.client.get(base+'/outputs/unlisted.txt').status_code,404)
        self.register('ConversationOther');self.assertEqual(self.client.get(base+'/files/resume.docx').status_code,404)

    def test_script_approval_downloads_exact_snapshot(self):
        alice=self.register('ConversationSnapshot');row=task();row['input']['skill']='demo'
        with account_scope(alice):
            skills.install('demo',{'SKILL.md':b'# demo','run.py':b'print("original")'})
            row['skill_info']=skills.snapshot('demo',agent.snapshot_dir(row))
            skills.install('demo',{'SKILL.md':b'# edited','run.py':b'print("changed")'},replace=True)
        base=self.seed(alice,row)
        self.assertEqual(self.client.get(base+'/skill-file',params={'path':'run.py'}).content,b'print("original")')
        self.assertEqual(self.client.get(base+'/skill-file',params={'path':'../escape'}).status_code,404)
        self.register('ConversationSnapshotOther');self.assertEqual(self.client.get(base+'/skill-file',params={'path':'run.py'}).status_code,404)

    def test_discovered_original_download_checks_account_changes_and_revoked_grants(self):
        from backend import general_tools
        from backend.agent_file_delivery import enrich
        alice=self.register('FoundFilesAlice');row=task()
        external=tempfile.TemporaryDirectory();self.addCleanup(external.cleanup)
        folder=Path(external.name)
        original=folder/'中文 #原文件.pdf';original.write_bytes(b'%PDF synthetic original')
        with account_scope(alice):
            general_tools.save_grants([str(folder)])
            enrich(row,'list_files',{}, {'items':[{'path':str(original)}]})
        base=self.seed(alice,row)
        link=next(iter(row['file_results']))
        response=self.client.get(link)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.content,original.read_bytes())
        self.assertIn('attachment',response.headers['content-disposition'])
        self.assertEqual(response.headers['x-content-type-options'],'nosniff')
        self.assertEqual(self.client.get(base+'/discovered-files/not-issued').status_code,404)
        original.write_bytes(b'%PDF changed after search')
        self.assertEqual(self.client.get(link).status_code,409)
        with account_scope(alice):
            general_tools.save_grants([])
        self.assertEqual(self.client.get(link).status_code,404)
        self.register('FoundFilesBob')
        self.assertEqual(self.client.get(link).status_code,404)

    def test_discovered_download_missing_file_and_lan_mode_are_blocked(self):
        from backend import general_tools
        from backend.agent_file_delivery import enrich
        alice=self.register('FoundFilesMissing');row=task()
        external=tempfile.TemporaryDirectory();self.addCleanup(external.cleanup)
        folder=Path(external.name)
        original=folder/'original.txt';original.write_text('synthetic')
        with account_scope(alice):
            general_tools.save_grants([str(folder)])
            enrich(row,'list_files',{}, {'items':[{'path':str(original)}]})
        self.seed(alice,row)
        link=next(iter(row['file_results']))
        from fastapi import HTTPException
        with account_scope(alice), patch('backend.server_mode.enabled',return_value=True):
            with self.assertRaises(HTTPException) as blocked:
                asyncio.run(api.discovered_file(row['id'],next(iter(row['discovered_files']))))
            self.assertEqual(blocked.exception.status_code,403)
        original.unlink()
        self.assertEqual(self.client.get(link).status_code,404)

    def test_large_original_file_download_does_not_require_text_parsing(self):
        from backend import general_tools
        from backend.agent_file_delivery import enrich
        alice=self.register('LargeFoundFile');row=task()
        external=tempfile.TemporaryDirectory();self.addCleanup(external.cleanup)
        original=Path(external.name)/'雷达教材.pdf'
        with original.open('wb') as output:
            output.write(b'%PDF-test')
            output.seek(76*1024*1024-1);output.write(b'0')
        with account_scope(alice):
            general_tools.save_grants([external.name])
            enrich(row,'list_files',{}, {'items':[{'path':str(original)}]})
        self.seed(alice,row)
        response=self.client.get(next(iter(row['file_results'])))
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.content),76*1024*1024)
        self.assertEqual(int(response.headers['content-length']),76*1024*1024)
        self.assertEqual(response.content[:9],b'%PDF-test')
        self.assertEqual(response.content[-1:],b'0')

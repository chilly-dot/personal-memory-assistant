"""General tools exercise real files/processes; network and model use fixtures."""
import asyncio
import io
import json
import os
import shutil
import socket
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from backend import conversation_agent as agent, general_tools as tools, job_agent as jobs
from backend.runtime_paths import account_scope
from backend.tests.test_conversation_agent import task, decision
from backend.tool_registry import ToolRegistry, ToolSpec, EmptyInput


class GeneralToolsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.project = self.root / 'project'; self.project.mkdir()
        self.patches = [patch('backend.runtime_paths.ROOT_DATA_DIR', self.root / 'private'),
                        patch.object(tools, 'PROJECT_ROOT', self.project)]
        for p in self.patches: p.start()
        self.scope = account_scope('tools-' + uuid4().hex); self.scope.__enter__()
        self.row = task()
        tools.workspace(self.row).mkdir(parents=True)

    def tearDown(self):
        self.scope.__exit__(None, None, None)
        for p in reversed(self.patches): p.stop()
        self.temp.cleanup()

    def args(self, name, args):
        return agent.validate_decision(self.row, agent.Decision(tool=name, reason='测试实际工具', arguments=args))

    async def call(self, name, args):
        return await agent.execute(self.row, name, self.args(name, args))

    async def change(self, name, args):
        args = self.args(name, args)
        tools.prepare_change(self.row, name, args)
        return await agent.execute(self.row, name, args)

    async def test_single_registry_drives_schema_permissions_validation_and_dispatch(self):
        catalog = agent.TOOLS.catalog()
        native = {t['function']['name']:t['function'] for t in agent.native_tools()}
        self.assertEqual(set(native), {t['name'] for t in catalog})
        for spec in catalog:
            self.assertTrue(spec['description'])
            self.assertIn(spec['permission'], ('read','confirm','execute','memory'))
            self.assertIn(spec['description'], native[spec['name']]['description'])
            self.assertEqual(agent.TOOLS.needs_approval(spec['name']), spec['permission'] in ('confirm','execute'))
            for key in spec['parameters']['properties']:
                self.assertEqual(native[spec['name']]['parameters']['properties'][key], spec['parameters']['properties'][key])
        self.assertNotIn('commit_resume', native)
        with self.assertRaises(ValueError): agent.Decision(tool='unregistered', reason='不可调用')
        with self.assertRaises(ValueError): agent.Decision(tool='generate_ppt', reason='不可绕过大纲')
        with self.assertRaises(ValueError): self.args('read_file', {'path':'a.txt','permission':'full'})
        registry = ToolRegistry()
        spec = ToolSpec('one','只有一个',EmptyInput,'read',AsyncMock(return_value={'ok':True}))
        registry.register(spec)
        self.assertEqual(await registry.dispatch({},'one',{}), {'ok':True})
        with self.assertRaises(ValueError): registry.register(spec)

    async def test_grants_are_account_scoped_and_path_escape_is_blocked(self):
        outside = self.root / 'outside'; outside.mkdir()
        with self.assertRaises(ValueError): tools.safe_path(str(outside), self.row)
        tools.save_grants([str(outside)])
        self.assertEqual(tools.safe_path(str(outside), self.row), outside)
        with account_scope('another-' + uuid4().hex):
            with self.assertRaises(ValueError): tools.safe_path(str(outside), task())
        for path in (str(self.root / 'private'), '.git/config', '.env', 'credentials.key', '../escape.txt'):
            with self.subTest(path=path), self.assertRaises(ValueError): tools.safe_path(path, self.row)
        self.assertEqual(tools.safe_path(str(tools.workspace(self.row) / 'out.txt'), self.row).name, 'out.txt')
        with self.assertRaises(ValueError): tools.safe_path(str(tools.workspace(task()) / 'out.txt'), self.row)
        tools.save_grants([])
        with self.assertRaises(ValueError): tools.safe_path(str(outside), self.row)

    async def test_future_registered_tool_is_discovered_selected_and_permission_gated(self):
        registry = agent.build_registry(frozenset())
        reader = AsyncMock(return_value={'found':'真实工具结果'})
        writer = AsyncMock(side_effect=ValueError('模拟写入失败'))
        registry.register(ToolSpec('future_read','新增只读能力',EmptyInput,'read',reader))
        registry.register(ToolSpec('future_write','新增写入能力',EmptyInput,'confirm',writer))
        store = jobs.TaskStore(); store.save(self.row)
        with patch.object(agent,'TOOLS',registry), \
             patch.object(agent.llm_client,'chat',AsyncMock(side_effect=[decision('future_read'),decision('future_write')])) as model:
            await agent.run(store,self.row['id'])
            self.assertIn('future_read',[t['function']['name'] for t in model.call_args.kwargs['tools']])
            row = store.get(self.row['id'])
            self.assertEqual(row['status'],'waiting_approval')
            reader.assert_awaited_once(); writer.assert_not_awaited()
            pending = row['pending']; row['status']='running'; store.save(row)
            with patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('finish',message='写入失败，尚未完成'))):
                await agent.run(store,row['id'],pending)
            writer.assert_awaited_once()
            self.assertTrue(store.get(row['id'])['observations'][-1]['result']['may_have_written'])

    async def test_symlink_escape_blocked(self):
        outside = self.root / 'outside'; outside.mkdir()
        link = self.project / 'escape'
        try: link.symlink_to(outside, target_is_directory=True)
        except OSError: self.skipTest('Windows未允许创建符号链接')
        with self.assertRaises(ValueError): tools.safe_path(str(link / 'secret.txt'), self.row)

    async def test_find_files_publishes_downloads_even_when_model_only_replies_with_path(self):
        name='雷达资料 #1.pdf'
        original=self.project/name
        original.write_bytes(b'%PDF synthetic original')
        store=jobs.TaskStore(); store.save(self.row)
        await agent.perform(store,self.row,'list_files',self.args('list_files',{'pattern':'*.pdf'}))
        saved=store.get(self.row['id'])
        result=saved['observations'][-1]['result']['items'][0]
        self.assertEqual(result['filename'],name)
        self.assertIn('/discovered-files/',result['download'])
        self.assertEqual(saved['file_results'][result['download']]['filename'],name)
        self.assertEqual(len(saved['discovered_files']),1)
        await agent.perform(store,self.row,'list_files',self.args('list_files',{'pattern':'*.pdf'}))
        self.assertEqual(len(self.row['discovered_files']),1)

    async def test_delivery_ignores_directories_credentials_web_data_and_missing_files(self):
        from backend.agent_file_delivery import enrich
        (self.project/'folder').mkdir()
        (self.project/'.env').write_text('synthetic-secret')
        body={'items':[{'path':str(self.project/p)} for p in ('folder','.env','missing.pdf')]}
        enrich(self.row,'list_files',{},body)
        self.assertFalse(self.row['file_results'])
        (self.project/'normal.txt').write_text('synthetic')
        enrich(self.row,'read_webpage',{}, {'items':[{'path':str(self.project/'normal.txt')}]})
        self.assertFalse(self.row['file_results'])

    async def test_nested_attachment_download_uses_original_name_and_account_scope(self):
        from backend.api.attachments import save_upload
        from backend.agent_file_delivery import enrich
        meta=save_upload('论文 #中文.pdf','application/pdf',b'%PDF synthetic')
        result={'items':[{'title':'资料','attachments':[meta]}]}
        enrich(self.row,'search_knowledge',{},result)
        link=next(iter(self.row['file_results'].values()))
        self.assertEqual(link['filename'],'论文 #中文.pdf')
        self.assertEqual(link['download'],'/api/attachments/'+meta['file_id'])
        with account_scope('other-'+uuid4().hex):
            other=task()
            enrich(other,'search_knowledge',{}, {'items':[{'file_id':meta['file_id']}]})
            self.assertFalse(other['file_results'])

    async def test_write_edit_copy_move_and_conflicting_approval(self):
        path = self.project / 'notes.txt'
        with self.assertRaisesRegex(ValueError, '确认'):
            await self.call('write_file', {'path':str(path),'content':'one'})
        args = self.args('write_file', {'path':str(path),'content':'第一行\n第二行'})
        preview = tools.prepare_change(self.row,'write_file',args)
        self.assertFalse(path.exists()); self.assertIn('+第一行', preview['diff'])
        await agent.execute(self.row,'write_file',args)
        edit = self.args('edit_file', {'path':str(path),'old_text':'第一行','new_text':'新的一行'})
        tools.prepare_change(self.row,'edit_file',edit)
        path.write_text('用户已手动更新',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'变化'):
            await agent.execute(self.row,'edit_file',edit)
        self.assertEqual(path.read_text(encoding='utf-8'),'用户已手动更新')
        await self.change('edit_file', {'path':str(path),'old_text':'手动','new_text':'本人'})
        await self.change('copy_file', {'path':str(path),'destination':'copied.txt'})
        await self.change('move_file', {'path':'copied.txt','destination':'moved.txt'})
        self.assertFalse((self.project/'copied.txt').exists())
        self.assertEqual((self.project/'moved.txt').read_text(encoding='utf-8'),'用户已本人更新')
        with self.assertRaisesRegex(ValueError,'存在'):
            await self.change('copy_file', {'path':str(path),'destination':'moved.txt'})
        await self.change('make_directory', {'path':'new-dir'})
        self.assertTrue((self.project/'new-dir').is_dir())

    async def test_loop_does_not_write_until_approved_then_observes_result(self):
        row = self.row; store = jobs.TaskStore(); store.save(row)
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('write_file',{'path':'planned.txt','content':'已确认内容'}))):
            await agent.run(store,row['id'])
        row = store.get(row['id'])
        self.assertEqual(row['status'],'waiting_approval'); self.assertFalse((self.project/'planned.txt').exists())
        self.assertIn('+已确认内容',row['pending']['preview']['diff'])
        pending = row['pending']; row['status']='running'; store.save(row)
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('finish',message='文件已创建'))):
            await agent.run(store,row['id'],pending)
        self.assertEqual((self.project/'planned.txt').read_text(encoding='utf-8'),'已确认内容')
        self.assertEqual(store.get(row['id'])['observations'][-1]['result']['operation'],'write_file')

    async def test_file_listing_search_and_pagination(self):
        (self.project/'a.txt').write_text('line\nneedle\n'+'x'*13000,encoding='utf-8')
        (self.project/'.git').mkdir(); (self.project/'.git'/'hidden.txt').write_text('needle')
        result = await self.call('list_files', {'recursive':True,'pattern':'*.txt'})
        self.assertEqual(len(result['items']),1)
        result = await self.call('search_files', {'recursive':True,'query':'needle'})
        self.assertEqual(result['items'][0]['matches'][0]['line'],2)
        first = await self.call('read_file', {'path':'a.txt'})
        rest = await self.call('read_file', {'path':'a.txt','offset':first['next_offset']})
        self.assertEqual(first['text']+rest['text'],(self.project/'a.txt').read_bytes().decode('utf-8'))

    async def test_documents_word_excel_powerpoint_pdf_and_account_attachments(self):
        from docx import Document
        from openpyxl import Workbook
        from backend.api.attachments import save_upload
        import fitz
        doc = Document(); doc.add_paragraph('真实段落'); doc.add_table(rows=1,cols=1).cell(0,0).text='表格内容'
        doc.save(self.project/'notes.docx')
        wb = Workbook(); wb.active['A1']='真实单元格'; wb.save(self.project/'sheet.xlsx'); wb.close()
        with zipfile.ZipFile(self.project/'deck.pptx','w') as package:
            package.writestr('ppt/slides/slide1.xml','<p:sld xmlns:p="p" xmlns:a="a"><a:t>第一页内容</a:t></p:sld>')
        pdf = fitz.open(); pdf.new_page().insert_text((40,40),'Synthetic PDF text'); pdf.save(self.project/'paper.pdf'); pdf.close()
        for name, text in [('notes.docx','表格内容'),('sheet.xlsx','真实单元格'),('deck.pptx','第一页内容'),('paper.pdf','Synthetic PDF text')]:
            result = await self.call('parse_document',{'path':name})
            self.assertIn(text,result['text'])
        attachment = save_upload('deck.pptx','application/octet-stream',(self.project/'deck.pptx').read_bytes())
        self.assertIn('第一页内容',(await self.call('parse_document',{'file_id':attachment['file_id']}))['text'])
        with account_scope('foreign-'+uuid4().hex):
            with self.assertRaisesRegex(ValueError,'账号'):
                await self.call('parse_document',{'file_id':attachment['file_id']})
        (self.project/'legacy.doc').write_bytes(b'legacy')
        with self.assertRaisesRegex(ValueError,'转换'):
            await self.call('parse_document',{'path':'legacy.doc'})

    async def test_python_real_process_outputs_and_nonzero_exit(self):
        result = await self.call('run_python',{'code':"import os,pathlib\nprint(sum([1,2,3]))\npathlib.Path(os.environ['PSNMORY_WORKSPACE'],'result.txt').write_text('output',encoding='utf-8')"})
        self.assertEqual(result['exit_code'],0); self.assertIn('6',result['output'])
        self.assertEqual(result['outputs'][0]['name'],'result.txt')
        result = await self.call('run_python',{'code':"raise RuntimeError('synthetic failure')"})
        self.assertNotEqual(result['exit_code'],0); self.assertIn('error',result)
        result = await self.call('run_python',{'code':'import time;time.sleep(20)','timeout':1})
        self.assertIn('上限',result['error'])

    async def test_shell_real_process_and_approval_permission(self):
        if not (shutil.which('pwsh') or shutil.which('powershell')):
            self.skipTest('没有PowerShell')
        self.assertTrue(agent.TOOLS.needs_approval('run_powershell'))
        result = await self.call('run_powershell',{'command':"Write-Output '命令成功'"})
        self.assertEqual(result['exit_code'],0); self.assertIn('命令成功',result['output'])
        result = await self.call('run_powershell',{'command':"throw '命令错误'"})
        self.assertNotEqual(result['exit_code'],0); self.assertIn('error',result)

    async def test_date_math_month_end_negative_workdays_and_holidays(self):
        result = await self.call('date_calculate',{'operation':'add','start':'2026-01-31','amount':1,'unit':'months'})
        self.assertTrue(result['datetime'].startswith('2026-02-28'))
        result = await self.call('date_calculate',{'operation':'add','start':'2026-10-16','amount':1,'unit':'workdays','holidays':['2026-10-19']})
        self.assertTrue(result['datetime'].startswith('2026-10-20'))
        result = await self.call('date_calculate',{'operation':'workdays','start':'2026-10-19','end':'2026-10-16'})
        self.assertEqual(result['workdays'],-1)
        result = await self.call('date_calculate',{'operation':'difference','start':'2026-10-15T08:00:00+08:00','end':'2026-10-15T01:00:00+00:00'})
        self.assertEqual(result['seconds'],3600)


class NetworkTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_network_and_redirect_are_rejected(self):
        private = [(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',443))]
        for url in ['https://127.0.0.1/','http://169.254.169.254/','https://internal.example/']:
            with patch.object(socket,'getaddrinfo',return_value=private):
                with self.assertRaisesRegex(ValueError,'内网'):
                    await tools.public_url(url)
        with self.assertRaises(ValueError): await tools.public_url('file:///secret')
        transport = httpx.MockTransport(lambda r: httpx.Response(302,headers={'location':'http://127.0.0.1/api/settings'}))
        real_client = httpx.AsyncClient
        async def check(url):
            if '127.0.0.1' in url: raise ValueError('内网')
            return '93.184.216.34'
        with patch.object(tools,'public_url',side_effect=check), \
             patch.object(tools.httpx,'AsyncClient',side_effect=lambda **kw:real_client(transport=transport,**kw)):
            with self.assertRaisesRegex(ValueError,'内网'):
                await tools.fetch_public('https://public.example/')

    async def test_connection_pins_validated_address_with_original_tls_host(self):
        requests = []
        def respond(request):
            requests.append(request)
            return httpx.Response(200,headers={'content-type':'text/plain'},text='public text')
        real_client = httpx.AsyncClient
        with patch.object(tools,'public_url',AsyncMock(return_value='93.184.216.34')), \
             patch.object(tools.httpx,'AsyncClient',side_effect=lambda **kw:real_client(transport=httpx.MockTransport(respond),**kw)):
            url, raw, _, _ = await tools.fetch_public('https://public.example/a')
        self.assertEqual(url,'https://public.example/a'); self.assertEqual(raw,b'public text')
        self.assertEqual(requests[0].url.host,'93.184.216.34')
        self.assertEqual(requests[0].headers['Host'],'public.example')
        self.assertEqual(requests[0].extensions['sni_hostname'],'public.example')

    async def test_search_sources_and_fetch_html_ignore_script(self):
        raw = b'<rss><channel><item><title>Source</title><link>https://public.example/a</link><description>real snippet</description></item></channel></rss>'
        with patch.object(tools,'fetch_public',AsyncMock(return_value=('https://search.example',raw,'utf-8','application/rss+xml'))):
            result = await tools.web_search({'query':'test','limit':5})
        self.assertEqual(result['items'][0]['url'],'https://public.example/a')
        self.assertFalse(result['items'][0]['page_fetched'])
        raw = b'<html><title>Title</title><script>secret script</script><main>Real text</main></html>'
        with patch.object(tools,'fetch_public',AsyncMock(return_value=('https://public.example/a',raw,'utf-8','text/html'))):
            result = await tools.execute({},'read_webpage',{'url':'https://public.example/a','offset':0})
        self.assertIn('Real text',result['text']); self.assertNotIn('secret script',result['text'])
        with patch.object(tools,'fetch_public',AsyncMock(side_effect=ValueError('captcha'))):
            with self.assertRaisesRegex(ValueError,'暂不可用'):
                await tools.web_search({'query':'test','limit':5})


class ToolsAPITests(unittest.TestCase):
    def test_catalog_authenticated_and_grants_not_shared_across_accounts(self):
        from backend.main import app
        with tempfile.TemporaryDirectory() as temporary, \
             patch('backend.runtime_paths.ROOT_DATA_DIR',Path(temporary)/'data'), \
             patch('backend.accounts.ROOT_DATA_DIR',Path(temporary)/'data'), \
             patch.object(app.state,'allow_legacy_test_access',False), TestClient(app) as client:
            self.assertEqual(client.get('/api/conversation-agent/tools').status_code,401)
            client.post('/api/auth/register',json={'username':'Tools Alice','password':'synthetic-password'})
            response = client.get('/api/conversation-agent/tools')
            self.assertEqual(response.status_code,200)
            self.assertIn('parameters',response.json()['tools'][0])
            self.assertEqual(client.post('/api/conversation-agent/tool-directories',json={'allowed_directories':[temporary]}).status_code,200)
            self.assertEqual(client.post('/api/conversation-agent/tool-directories',json={'allowed_directories':['relative-path']}).status_code,422)
            client.post('/api/auth/register',json={'username':'Tools Bob','password':'synthetic-password'})
            self.assertEqual(client.get('/api/conversation-agent/tools').json()['directories']['allowed_directories'],[])

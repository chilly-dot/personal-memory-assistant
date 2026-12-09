"""Real document structure, hash freshness, scoped evidence and API checks."""
import os
import unittest
import zipfile
from unittest.mock import AsyncMock, patch

from backend import document_evidence as evidence, file_resources as files, ai_quality, conversation_agent as agent, job_agent as jobs
from backend.api.attachments import save_upload
from backend.evaluation.workflow_cases import build_files
from backend.runtime_paths import account_scope
from backend.tests import test_general_tools as general_fixtures, test_conversation_agent as fixtures
task=fixtures.task


class EvidenceTests(unittest.IsolatedAsyncioTestCase):
    setUp=general_fixtures.GeneralToolsTests.setUp
    tearDown=general_fixtures.GeneralToolsTests.tearDown

    def fixture(self,name):
        build_files(self.project)
        return self.project/name

    async def read(self,name='会议安排.txt'):
        path=self.fixture(name)
        metadata=save_upload(name,None,path.read_bytes())
        self.row['input']['attachments']=[metadata]
        store=jobs.TaskStore();store.save(self.row)
        await agent.perform(store,self.row,'read_attachment',{'file_id':metadata['file_id'],'offset':0})
        result=self.row['observations'][-1]['result']
        self.assertNotIn('error',result)
        return result

    async def test_invalid_citation_can_recover_as_scoped_unknown_without_repeating_read(self):
        await self.read('Atlas_policy.pdf')
        original = next(item for item in self.row['evidence_sources'].values() if '480' in item['text'])
        self.row['input']['text'] = 'Atlas项目允许现金预支吗？资料没有说明就说未知。'
        self.row['messages'] = [{'role': 'user', 'content': self.row['input']['text']}]
        self.row['status'] = 'running'
        store = jobs.TaskStore()
        store.save(self.row)
        invalid = fixtures.decision('finish', {'citations': [{'source_id': original['source_id'],
            'quote': original['text'], 'claim': '上限为580元。'}]}, '上限为580元。')
        unknown = fixtures.decision('finish', {'outcome': 'not_found', 'citations': [],
            'source_ids': [original['source_id']]}, '本次读取的资料未说明是否允许现金预支，无法确定。')
        with patch.object(agent.llm_client, 'chat', AsyncMock(side_effect=[invalid, unknown])) as model:
            await agent.run(store, self.row['id'])
        saved = store.get(self.row['id'])
        self.assertEqual(saved['status'], 'completed')
        self.assertEqual(model.await_count, 2)
        feedback = next(item['result'] for item in saved['observations'] if item['tool'] == 'validation')
        self.assertIn('not_found', feedback['guidance'])
        self.assertIn('message', feedback['guidance'])
        self.assertEqual(sum(item['tool'] == 'read_attachment' for item in saved['observations']), 1)
        self.assertEqual(saved['citations'], [])

    async def test_physical_positions_preserve_blank_pages_paragraphs_and_lines(self):
        cases=[('Atlas_policy.pdf','480',{'type':'pdf_page','page':3}),
               ('课程通知.docx','23:59',{'type':'paragraph','paragraph':3}),
               ('课程通知.docx','08:00',{'type':'table_row','table':1,'row':1}),
               ('Nimbus_specs.pptx','36',{'type':'slide','slide':2}),
               ('会议安排.txt','顾溪',{'type':'line','line':4})]
        for name,quote,expected in cases:
            doc=evidence.extract(self.fixture(name))
            found=next(s for s in doc['segments'] if quote in doc['text'][s['start']:s['end']])
            self.assertTrue(all(found['locator'][k]==v for k,v in expected.items()))

    async def test_ppt_order_uses_presentation_relationships(self):
        path=self.fixture('Nimbus_specs.pptx')
        with zipfile.ZipFile(path,'a') as archive:
            archive.writestr('ppt/presentation.xml','<p:presentation xmlns:p="p" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><p:sldId r:id="second"/><p:sldId r:id="first"/></p:presentation>')
            archive.writestr('ppt/_rels/presentation.xml.rels','<Relationships><Relationship Id="first" Target="slides/slide1.xml"/><Relationship Id="second" Target="slides/slide2.xml"/></Relationships>')
        doc=evidence.extract(path)
        self.assertIn('36',doc['text'][:doc['segments'][0]['end']])
        self.assertEqual(doc['segments'][0]['locator']['slide'],1)

    async def test_window_is_contiguous_and_bounded_without_losing_lines(self):
        path=self.project/'many.txt';path.write_text('\n'.join('line '+str(i) for i in range(70)),encoding='utf-8')
        doc=evidence.extract(path);offset=0;collected=[]
        while True:
            part=evidence.window(doc,offset);collected.append(part['text'])
            self.assertLessEqual(len(part['locations']),16)
            if part['next_offset'] is None:break
            self.assertGreater(part['next_offset'],offset);offset=part['next_offset']
        self.assertEqual(''.join(collected),doc['text'])

    async def test_scanned_page_has_no_invented_text_or_position(self):
        doc=evidence.extract(self.fixture('Scan_only.pdf'))
        self.assertEqual(doc['segments'],[]);self.assertEqual(doc['text'],'')
        metadata=save_upload('Scan_only.pdf',None,self.fixture('Scan_only.pdf').read_bytes())
        with self.assertRaises(ValueError):await agent.execute(self.row,'read_attachment',{'file_id':metadata['file_id'],'offset':0})

    async def test_real_read_quote_and_claim_checks_and_finish_contract(self):
        result=await self.read();sid=result['evidence'][-1]['source_id']
        citation={'source_id':sid,'quote':'负责人：顾溪，会议地点：河湾402。','claim':'负责人是顾溪'}
        quality=ai_quality.finish_check(self.row,[],[citation],'负责人是顾溪，地点为河湾402。')
        self.assertEqual(quality['located_quotes'],1)
        detail=evidence.detail(self.row,self.row['citations'][0]['id'])
        self.assertEqual(detail['status'],'current');self.assertEqual(detail['locator']['line'],4)
        self.assertIsNone(detail['preview_url'])
        for bad in [dict(citation,source_id='made-up'),dict(citation,quote='负责人：不存在'),dict(citation,claim='回答没有说的话')]:
            with self.assertRaises(ValueError):ai_quality.finish_check(self.row,[],[bad],'负责人是顾溪')
        with self.assertRaisesRegex(ValueError,'缺少'):ai_quality.finish_check(self.row,[],[],'顾溪')
        ai_quality.finish_check(self.row,[],[],'资料不足',outcome='not_found')

    async def test_hash_rejects_same_size_same_mtime_mutation_and_deleted_sources(self):
        result=await self.read();sid=result['evidence'][-1]['source_id'];original=self.row['evidence_sources'][sid]
        citation={'source_id':sid,'quote':'顾溪'}
        ai_quality.finish_check(self.row,[],[citation],'顾溪')
        saved=self.row['citations'][0]['id'];path=files.resolve(files.get(original['resource_id']));stat=path.stat()
        path.write_bytes(path.read_bytes().replace('顾溪'.encode(),'林海'.encode()));os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        self.assertEqual(files.status(files.get(original['resource_id'])),'available')
        with self.assertRaisesRegex(ValueError,'内容已变化'):evidence.build(self.row,[citation],'顾溪')
        self.assertEqual(evidence.detail(self.row,saved)['status'],'stale')
        path.unlink();self.assertEqual(evidence.detail(self.row,saved)['status'],'stale')

    async def test_evidence_size_cap_and_restore_remove_receipts(self):
        result=await self.read();resource=files.get(result['resource_id'])
        self.row['evidence_sources']={str(i):{'text':'bounded'} for i in range(200)}
        output={'text':'new quote','offset':0,'content_sha256':'a'*64,'locations':[{'start':0,'end':9,'locator':{'type':'line','line':1}}]}
        evidence.attach(self.row,resource,output)
        self.assertTrue(output['evidence_budget_exhausted']);self.assertEqual(output['evidence'],[])
        self.row['citations']=[{'id':'old'}]
        restored=agent.prepare_restore(self.row)
        self.assertEqual(restored['citations'],[]);self.assertEqual(restored['evidence_sources'],{})

    async def test_repeated_quote_requires_explicit_position(self):
        result=await self.read();sid=result['evidence'][-1]['source_id'];source=self.row['evidence_sources'][sid]
        self.row['evidence_sources']['duplicate']={**source,'source_id':'duplicate'}
        with self.assertRaisesRegex(ValueError,'多个位置'):
            evidence.build(self.row,[{'source_id':result['memory_source_id'],'quote':'顾溪'}],'顾溪')
        self.assertEqual(evidence.build(self.row,[{'source_id':sid,'quote':'顾溪'}],'顾溪')[0]['locator']['line'],4)

    async def test_cross_position_legacy_quote_cannot_bypass_located_checks(self):
        result=await self.read()
        with self.assertRaisesRegex(ValueError,'拆分引文'):
            evidence.build(self.row,[{'source_id':result['memory_source_id'],'quote':result['text']}],'合成事实')

    async def test_feedback_exposes_only_static_actionable_hint(self):
        from backend.tool_validation import validation_feedback
        result=await self.read();sid=result['evidence'][-1]['source_id']
        try:evidence.build(self.row,[{'source_id':sid,'quote':'顾溪','claim':'private-input-marker'}],'顾溪')
        except evidence.EvidenceError as error:feedback=validation_feedback(error,'finish')
        self.assertEqual(feedback['errors'][0]['field'],'citations.claim')
        self.assertNotIn('private-input-marker',str(feedback))

    async def test_office_archive_preflight_prevents_large_expansion(self):
        path=self.project/'large.docx'
        with zipfile.ZipFile(path,'w') as archive:
            for i in range(3001):archive.writestr(str(i),'')
        with self.assertRaisesRegex(ValueError,'解压'):evidence.extract(path)


class EvidenceEndpoints(unittest.TestCase):
    setUp=fixtures.EndpointTests.setUp
    tearDown=fixtures.EndpointTests.tearDown
    register=fixtures.EndpointTests.register

    def test_task_and_account_scoping_preview_headers_and_staleness(self):
        alice=self.register('EvidenceAlice')
        with account_scope(alice):
            import tempfile
            from pathlib import Path
            with tempfile.TemporaryDirectory() as folder:
                path=build_files(Path(folder))/'Atlas_policy.pdf'
                meta=save_upload(path.name,None,path.read_bytes())
            row=task();resource=files.get(meta['resource_id']);doc=evidence.extract(files.resolve(resource))
            output=evidence.window(doc,0);evidence.attach(row,resource,output)
            sid=output['evidence'][-1]['source_id'];row['citations']=evidence.build(row,[{'source_id':sid,'quote':'480 CNY'}],'480 CNY')
            store=jobs.TaskStore();store.save(row);other=task();store.save(other)
            cid=row['citations'][0]['id'];identity=row['id']
        url=f'/api/conversation-agent/tasks/{identity}/citations/{cid}'
        self.assertEqual(self.client.get(f'/api/conversation-agent/tasks/{other["id"]}/citations/{cid}').status_code,404)
        detail=self.client.get(url).json();self.assertEqual(detail['status'],'current')
        self.assertTrue(detail['preview_url'].endswith('#page=3'))
        preview=self.client.get(detail['preview_url']);self.assertEqual(preview.status_code,200)
        self.assertEqual(preview.headers['content-type'],'application/pdf');self.assertEqual(preview.headers['content-disposition'],'inline')
        self.assertEqual(preview.headers['x-content-type-options'],'nosniff')
        with account_scope(alice):
            path=files.resolve(resource);stat=path.stat();raw=path.read_bytes()
            path.write_bytes(raw[:-1]+(b'X' if raw[-1:]!=b'X' else b'Y'));os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
            self.assertEqual(files.status(resource),'available')
        self.assertEqual(self.client.get(detail['preview_url']).status_code,409)
        with account_scope(alice):files.resolve(resource).write_bytes(b'changed')
        self.assertEqual(self.client.get(url).json()['status'],'stale')
        self.assertIsNone(self.client.get(url).json()['preview_url'])
        self.assertEqual(self.client.get(detail['preview_url']).status_code,409)
        with account_scope(alice):text=save_upload('text.txt',None,b'text')
        self.assertEqual(self.client.get(f'/api/file-resources/{text["resource_id"]}/preview?version=1').status_code,415)
        self.register('EvidenceBob')
        self.assertEqual(self.client.get(url).status_code,404)
        self.assertEqual(self.client.get(detail['preview_url']).status_code,404)

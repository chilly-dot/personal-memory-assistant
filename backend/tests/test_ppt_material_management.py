"""Material isolation, deletion, document deduplication and whole-deck art budgets."""
import asyncio
import io
import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app
app.state.allow_legacy_test_access = True
from backend.api import ppt
from backend.config import config
from backend.pptgen import pipeline, uploads
from backend.pptgen.spec import DeckSpec, Outline
from backend.llm.client import llm_client


class MaterialManagementTests(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(app)

    def upload(self, text='论文方法与技术原文依据。'*35, name='paper.txt', uid=''):
        response=self.client.post('/api/ppt/upload',data={'upload_id':uid},files={'files':(name,text.encode(),'text/plain')})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def test_document_deduplication_uses_content_and_keeps_revision(self):
        original=self.upload();uid=original['upload_id']
        with patch('backend.api.importer._extract_text_bytes') as extract:
            same=self.upload(name='renamed.txt',uid=uid)
        self.assertFalse(same['changed']);self.assertEqual(same['revision'],original['revision'])
        self.assertEqual(len(same['files']),1);self.assertEqual(same['duplicates'][0]['existing_name'],'paper.txt')
        extract.assert_not_called()
        changed=self.upload(text='其他版本论文内容。'*35,uid=uid)
        self.assertEqual([f['name'] for f in changed['files']],['paper.txt','paper-2.txt'])
        self.assertGreater(changed['revision'],original['revision'])

    def test_duplicates_in_one_batch_and_legacy_groups_are_detected(self):
        content=b'legacy document'
        response=self.client.post('/api/ppt/upload',files=[('files',('a.txt',content,'text/plain')),('files',('b.txt',content,'text/plain'))])
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.json()['files']),1);self.assertEqual(len(response.json()['duplicates']),1)
        directory=ppt._upload_dir('b1b1b1b1b1b1');directory.mkdir(parents=True);(directory/'old.txt').write_bytes(content)
        response=self.client.post('/api/ppt/upload',data={'upload_id':directory.name},files={'files':('new.txt',content,'text/plain')})
        self.assertEqual(response.status_code,200);self.assertFalse(response.json()['changed'])
        self.assertEqual(response.json()['files'][0]['name'],'old.txt')

    def test_same_paper_can_be_used_in_an_independent_new_group(self):
        first=self.upload();second=self.upload()
        self.assertNotEqual(first['upload_id'],second['upload_id'])
        self.assertTrue(second['changed']);self.assertEqual(len(second['files']),1)

    def test_delete_paper_removes_its_text_and_auto_figures_but_keeps_manual_and_other_paper(self):
        first=self.upload();uid=first['upload_id'];self.upload(text='另一篇独立论文原文。'*40,name='other.txt',uid=uid)
        directory=ppt._upload_dir(uid);assets=directory/'assets_extracted';assets.mkdir(exist_ok=True)
        records=[{'file':'auto.png','source':'paper.txt','kind':'paper_figure'},
                 {'file':'panel.png','source':'paper.txt','kind':'paper_panel','parent_figure':'auto.png'},
                 {'file':'other.png','source':'other.txt','kind':'paper_figure'},
                 {'file':'manual.png','source_document':'paper.txt','kind':'manual_image',
                  'caption':'用户说明保留','vision_description':'cached old context','vision_signature':'old'}]
        for im in records:(assets/im['file']).write_bytes(b'fixture')
        uploads._atomic_write_json(directory/'figure-manifest.json',{'images':records})
        oid='b2b2b2b2b2b2';ppt._atomic_write_json(ppt._draft_path(oid),{'upload_id':uid,'source_texts':[['paper.txt','old source']]})
        before=uploads.status(directory)['revision']
        response=self.client.delete(f'/api/ppt/upload_documents/{uid}/paper.txt')
        self.assertEqual(response.status_code,200,response.text)
        now=response.json();self.assertEqual([f['name'] for f in now['files']],['other.txt'])
        self.assertGreater(now['revision'],before)
        self.assertFalse((directory/'paper.txt').exists());self.assertTrue((directory/'other.txt').exists())
        self.assertNotIn('paper.txt',uploads.read(directory/'source-texts.json'))
        self.assertEqual({im['file'] for im in now['extracted_images']},{'other.png','manual.png'})
        manual=next(im for im in now['extracted_images'] if im['kind']=='manual_image')
        self.assertEqual(manual['source_document'],'');self.assertEqual(manual['caption'],'用户说明保留')
        self.assertNotIn('vision_description',manual);self.assertTrue((assets/'manual.png').exists())
        self.assertFalse((assets/'auto.png').exists());self.assertFalse((assets/'panel.png').exists())
        self.assertFalse(ppt._draft_path(oid).exists())
        self.assertEqual(self.client.post('/api/ppt/generate',json={'outline_id':oid,'outline':{}}).status_code,404)
        stream=io.BytesIO();Image.new('RGB',(400,300),'green').save(stream,format='PNG')
        appended=self.client.post('/api/ppt/upload',data={'upload_id':uid},files={'files':('new.png',stream.getvalue(),'image/png')})
        self.assertEqual(appended.status_code,200,appended.text)
        old_manual=next(im for im in appended.json()['extracted_images'] if im['file']=='manual.png')
        self.assertEqual(old_manual['source_document'],'')

    def test_delete_group_preserves_completed_presentations_and_unrelated_materials(self):
        original=self.upload();other=self.upload(text='第二篇论文。'*40);uid=original['upload_id']
        oid='b3b3b3b3b3b3';ppt._atomic_write_json(ppt._draft_path(oid),{'upload_id':uid})
        finished=ppt._ppt_root()/'ppt-material-deletion-test';finished.mkdir()
        (finished/'deck.pptx').write_bytes(b'completed-deck')
        response=self.client.delete(f'/api/ppt/materials/{uid}')
        self.assertEqual(response.status_code,200,response.text)
        self.assertFalse(ppt._upload_dir(uid).exists());self.assertFalse(ppt._draft_path(oid).exists())
        self.assertTrue(ppt._upload_dir(other['upload_id']).exists())
        self.assertEqual((finished/'deck.pptx').read_bytes(),b'completed-deck')
        self.assertNotIn(uid,{i['upload_id'] for i in self.client.get('/api/ppt/materials').json()['items']})
        self.assertEqual(self.client.get(f'/api/ppt/upload_assets/{uid}').status_code,404)
        self.assertEqual(self.client.delete(f'/api/ppt/materials/{uid}').status_code,404)
        self.assertEqual(self.client.post('/api/ppt/upload',data={'upload_id':uid},files={'files':('x.txt',b'x','text/plain')}).status_code,404)

    def test_deletion_is_blocked_during_extraction_and_rejects_internal_files(self):
        original=self.upload();uid=original['upload_id'];directory=ppt._upload_dir(uid)
        uploads.change(directory,status='processing');uploads.RUNNING.add(str(directory))
        try:
            self.assertEqual(self.client.delete(f'/api/ppt/materials/{uid}').status_code,409)
            self.assertEqual(self.client.delete(f'/api/ppt/upload_documents/{uid}/paper.txt').status_code,409)
        finally:uploads.RUNNING.discard(str(directory))
        self.assertTrue((directory/'paper.txt').exists())
        self.assertEqual(self.client.delete(f'/api/ppt/upload_documents/{uid}/source-texts.json').status_code,404)
        self.assertTrue((directory/'source-texts.json').exists())
        self.assertEqual(self.client.delete('/api/ppt/materials/invalid-id').status_code,400)

    def plan(self, uid, limit, count=0):
        body={'title':'汇报','sections':[], 'slides':[
            {'title':f'概念{i}','core':'原文方法','layout':'illustration','art_prompt':'Document retrieval'} for i in range(count)]
            + [{'title':'方法','core':'原文方法','layout':'bullets'}]}
        with patch.object(config,'get_llm_cfg',return_value={'base_url':'mock','api_key':'fake'}), \
             patch.object(pipeline,'_digest_source',new=AsyncMock(return_value={})), \
             patch.object(llm_client,'chat',new=AsyncMock(return_value=json.dumps(body))) as model:
            response=self.client.post('/api/ppt/outline',json={'upload_id':uid,'page_target':'long','illustration_limit':limit,'image_selection':'manual'})
        return response,model

    def test_auto_repairs_zero_and_preserves_valid_chosen_count(self):
        uid=self.upload()['upload_id']
        for count in (0,2):
            response,model=self.plan(uid,'auto',count)
            self.assertEqual(response.status_code,200,response.text)
            outline=response.json()['outline']
            self.assertEqual(outline['illustration_mode'],'auto');self.assertEqual(outline['illustration_limit'],10)
            self.assertEqual(sum(s['layout']=='illustration' for s in outline['slides']),max(1,count))
            if not count:
                self.assertEqual(model.await_count,3)
            self.assertIn('Auto概念配图',model.call_args.args[0][0]['content'])
            self.assertIn('最多10张',model.call_args.args[0][0]['content'])

    def test_manual_ten_budget_and_invalid_budget_validation(self):
        uid=self.upload()['upload_id']
        response,_=self.plan(uid,10,10);self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['outline']['illustration_limit'],10)
        for value in (-1,11,'invalid'):
            response,_=self.plan(uid,value)
            self.assertEqual(response.status_code,422)

    def test_model_over_budget_is_repaired_or_rejected_before_generation(self):
        uid=self.upload()['upload_id']
        for limit,count in [('auto',11),(0,1),(2,3)]:
            response,model=self.plan(uid,limit,count)
            self.assertEqual(response.status_code,422,response.text)
            self.assertGreaterEqual(model.await_count,2)
            self.assertIn('预算',response.json()['detail'])

    def test_outline_context_contains_only_explicitly_selected_group(self):
        self.upload(text='OLD-PAPER-SECRET 旧论文原文。'*35,name='old.txt')
        uid=self.upload(text='NEW-PAPER-ONLY 新论文原文。'*35,name='new.txt')['upload_id']
        response,model=self.plan(uid,0)
        self.assertEqual(response.status_code,200,response.text)
        prompt=model.call_args.args[0][0]['content']
        self.assertIn('NEW-PAPER-ONLY',prompt);self.assertNotIn('OLD-PAPER-SECRET',prompt)

    def test_model_call_cannot_restore_a_deleted_group(self):
        uid=self.upload()['upload_id'];directory=ppt._upload_dir(uid)
        async def delete(*args,**kwargs):
            await ppt.remove_material_group(uid)
            return json.dumps({'title':'test','sections':[],'slides':[{'title':'方法','layout':'bullets','core':'原文方法'}]})
        with patch.object(config,'get_llm_cfg',return_value={'base_url':'mock','api_key':'fake'}), \
             patch.object(pipeline,'_digest_source',new=AsyncMock(return_value={})),patch.object(llm_client,'chat',side_effect=delete):
            response=self.client.post('/api/ppt/outline',json={'upload_id':uid})
        self.assertEqual(response.status_code,409,response.text);self.assertFalse(directory.exists())

    def test_generate_keeps_saved_budget_and_global_ten_cap(self):
        oid='b4b4b4b4b4b4'
        ppt._atomic_write_json(ppt._draft_path(oid),{'outline':{'illustration_limit':2},'source_texts':[['p.txt','原文'*150]]})
        response=self.client.post('/api/ppt/generate',json={'outline_id':oid,'outline':{'scenario':'literature','illustration_limit':10,
            'slides':[{'title':'c','layout':'illustration','art_prompt':'concept'} for _ in range(3)]}})
        self.assertEqual(response.status_code,400);self.assertIn('限制',response.json()['detail'])
        with self.assertRaises(ValueError):Outline(scenario='literature',illustration_limit=11)


class ConceptBudgetTests(unittest.TestCase):
    def spec(self,count):
        return DeckSpec(scenario='literature',qa_profile='group-meeting',slides=
            [{'layout':'illustration','art_prompt':'concept','title':f'Concept{i}'} for i in range(count)]
            + [{'layout':'figureLeft','figure':f'paper{i}.png'} for i in range(15)])

    def test_pipeline_checks_entire_deck_before_any_paid_request(self):
        with patch('backend.pptgen.illustrations.generate_illustration',new=AsyncMock()) as generate:
            for budget,count in [(10,11),(50,11),(0,1),(2,3)]:
                with self.assertRaisesRegex(RuntimeError,'张数限制'):
                    asyncio.run(pipeline._generate_concept_images('test',Path('unused'),self.spec(count),budget))
            generate.assert_not_awaited()

    def test_pipeline_generates_ten_once_each_and_does_not_count_paper_images(self):
        spec=self.spec(10)
        with tempfile.TemporaryDirectory() as temp, patch('backend.pptgen.illustrations.generate_illustration',new=AsyncMock(return_value='concept.png')) as generate,patch.object(pipeline,'set_stage'):
            root=Path(temp);(root/'assets').mkdir();(root/'assets'/'concept.png').write_bytes(b'fixture')
            asyncio.run(pipeline._generate_concept_images('test',root,spec,10))
        self.assertEqual(generate.await_count,10)
        self.assertEqual(sum('图像来源：AI 生成' in s.notes for s in spec.slides),10)
        self.assertFalse(any('AI 生成' in s.source for s in spec.slides))
        self.assertEqual(sum(s.figure.startswith('paper') for s in spec.slides),15)

    def test_pipeline_does_not_retry_failed_generation(self):
        with patch('backend.pptgen.illustrations.generate_illustration',new=AsyncMock(side_effect=RuntimeError('provider failure'))) as generate,patch.object(pipeline,'set_stage'):
            with self.assertRaisesRegex(RuntimeError,'provider failure'):
                asyncio.run(pipeline._generate_concept_images('test',Path('unused'),self.spec(3),3))
        self.assertEqual(generate.await_count,1)

"""Exact image counts, Auto minimum, omission failures and truthful job metadata."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from backend.main import app
app.state.allow_legacy_test_access = True
from backend.api import ppt
from backend.config import config
from backend.llm.client import llm_client
from backend.pptgen import pipeline
from backend.pptgen.planning import add_auto_concept
from backend.pptgen.spec import Outline, OutlineSlide, DeckSpec, DeckSlide


class ConceptCountTests(unittest.TestCase):
    def outline(self, slides):
        return Outline(scenario='literature', illustration_mode='auto', illustration_limit=10, slides=slides)

    def spec(self, count=1):
        return DeckSpec(scenario='literature', qa_profile='academic', slides=[DeckSlide(layout='illustration', title='模型结构', art_prompt='Conceptual modules') for _ in range(count)])

    def test_fallback_preserves_paper_figure_and_adds_corresponding_concept(self):
        o=self.outline([OutlineSlide(title='模型结构', layout='figureLeft', figure='original.png', core='原文方法')])
        self.assertTrue(add_auto_concept(o, 5))
        self.assertEqual(o.slides[0].figure,'original.png')
        self.assertEqual(o.slides[1].layout,'illustration')
        self.assertFalse(o.slides[1].figure)
        self.assertIn('原文方法',o.slides[1].art_prompt)

    def test_full_outline_converts_only_plain_method_page(self):
        o=self.outline([OutlineSlide(title='方法原理', core='依据原文'), OutlineSlide(title='实验结果', layout='chart', core='结果')])
        self.assertTrue(add_auto_concept(o,2))
        self.assertEqual(len(o.slides),2)
        self.assertEqual(o.slides[0].layout,'illustration')
        self.assertEqual(o.slides[1].layout,'chart')

    def test_fallback_rejects_results_and_full_figure_outlines(self):
        for slide in [OutlineSlide(title='模型性能对比', core='结果'), OutlineSlide(title='模型结构', layout='figureLeft', figure='paper.png', core='方法')]:
            o=self.outline([slide])
            self.assertFalse(add_auto_concept(o,1))
            self.assertEqual(o.slides[0],slide)

    def test_manual_shortfall_requests_model_repair_to_exact_count(self):
        client=TestClient(app)
        uid=client.post('/api/ppt/upload',files={'files':('count.txt',('原文方法依据。'*60).encode(),'text/plain')}).json()['upload_id']
        def body(count):
            return json.dumps({'slides':[{'title':'模型','layout':'illustration','core':'原文方法','art_prompt':'Modules'} for _ in range(count)]})
        with patch.object(config,'get_llm_cfg',return_value={'base_url':'mock','api_key':'fake'}),patch.object(pipeline,'_digest_source',new=AsyncMock(return_value={})),patch.object(llm_client,'chat',new=AsyncMock(side_effect=[body(1),body(3)])) as model:
            r=client.post('/api/ppt/outline',json={'upload_id':uid,'illustration_limit':3})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(len(r.json()['outline']['slides']),3)
        self.assertEqual(model.await_count,2)

    def test_generate_rejects_removed_auto_and_fixed_pages_before_api(self):
        client=TestClient(app)
        for i,(mode,budget) in enumerate([('auto',10),('manual',3)]):
            oid=f'aa123456789{i}'
            ppt._atomic_write_json(ppt._draft_path(oid),{'outline':{'illustration_mode':mode,'illustration_limit':budget},'source_texts':[['paper.txt','原文'*150]]})
            with patch.object(config,'get_image_gen_cfg') as cfg:
                r=client.post('/api/ppt/generate',json={'outline_id':oid,'outline':{'scenario':'literature','slides':[{'title':'方法'}]}})
            self.assertEqual(r.status_code,400,r.text)
            cfg.assert_not_called()

    def test_preflight_rejects_auto_zero_and_manual_shortfall_without_paid_request(self):
        with patch('backend.pptgen.illustrations.generate_illustration',new=AsyncMock()) as generate:
            for mode,budget,count in [('auto',10,0),('manual',3,2)]:
                with self.assertRaises(RuntimeError):
                    asyncio.run(pipeline._generate_concept_images('test',Path('unused'),self.spec(count),budget,mode))
            generate.assert_not_awaited()

    def test_invalid_concept_evidence_cannot_silently_omit_image_page(self):
        original='The dataset includes 1200 annotated images for training.'
        spec=DeckSpec(scenario='literature',qa_profile='academic',slides=[DeckSlide(title='数据'),DeckSlide(title='定义'),DeckSlide(title='错误概念',layout='illustration',art_prompt='Modules')])
        batch=[{'title':'数据','bullets':['图像数1200'],'evidence':[original]}, {'title':'定义','bullets':['标注图像'],'evidence':[original]}, {'title':'错误概念','bullets':['准确率100%'],'evidence':[original]}]
        with patch.object(pipeline,'_llm_json',new=AsyncMock(return_value=batch)):
            with self.assertRaisesRegex(RuntimeError,'概念配图页.*未通过'):
                asyncio.run(pipeline._fill_content(spec,original,'',original))

    def test_partial_api_failure_records_completed_count_and_does_not_retry(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(pipeline,'_ppt_root',return_value=Path(temp)):
            pid='ppt-fixture';root=Path(temp)/pid;(root/'assets').mkdir(parents=True)
            (root/'assets'/'concept.png').write_bytes(b'fixture')
            with patch('backend.pptgen.illustrations.generate_illustration',new=AsyncMock(side_effect=['concept.png',RuntimeError('HTTP 400')])) as generate:
                with self.assertRaisesRegex(RuntimeError,'已生成1/3张.*HTTP 400'):
                    asyncio.run(pipeline._generate_concept_images(pid,root,self.spec(3),3,'manual'))
            self.assertEqual(generate.await_count,2)
            self.assertEqual(json.loads((root/'meta.json').read_text(encoding='utf8'))['generated_illustrations'],1)

    def test_missing_image_file_is_not_reported_as_success(self):
        with tempfile.TemporaryDirectory() as temp,patch('backend.pptgen.illustrations.generate_illustration',new=AsyncMock(return_value='missing.png')):
            with self.assertRaisesRegex(RuntimeError,'未返回可用'):
                asyncio.run(pipeline._generate_concept_images('fixture',Path(temp),self.spec(),1,'manual'))

    def test_old_auto_zero_explained_without_mutating_finished_files(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(pipeline,'_ppt_root',return_value=Path(temp)):
            root=Path(temp)/'ppt-old';root.mkdir()
            pipeline._atomic_write_json(root/'meta.json',{'id':'ppt-old','status':'done','generated_illustrations':0})
            pipeline._atomic_write_json(root/'outline.json',{'illustration_mode':'auto','slides':[{'layout':'flow'}]})
            before=(root/'meta.json').read_bytes()
            result=pipeline.list_presentations()[0]
            self.assertIn('未调用生图接口',result['illustration_warning'])
            self.assertEqual((root/'meta.json').read_bytes(),before)

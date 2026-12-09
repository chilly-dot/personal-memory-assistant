"""Recover exact concept count and body length together, without losing evidence."""
import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from backend.main import app
app.state.allow_legacy_test_access = True
from backend.api import ppt
from backend.config import config
from backend.llm.client import llm_client
from backend.pptgen import pipeline
from backend.pptgen.planning import repair_fixed_outline
from backend.pptgen.spec import Outline, OutlineSlide


class JointPlanningTests(unittest.TestCase):
    def failing_outline(self):
        slides=[OutlineSlide(title=f'已有概念 {i}',layout='illustration',core=f'concept evidence {i}',art_prompt='Concept modules') for i in range(4)]
        slides += [OutlineSlide(title='模型结构',core='distinct model method evidence',section='方法')]
        slides += [OutlineSlide(title=f'研究背景 {i}',core=f'background evidence {i}',section='背景',need=f'original need {i}') for i in range(4)]
        slides += [OutlineSlide(title='实验结果',layout='figureLeft',figure='paper.png',core='original result evidence'),
                   OutlineSlide(title='性能对比',layout='table',core='original comparison evidence'),
                   OutlineSlide(title='框架图',layout='diagram',core='original diagram evidence'),
                   OutlineSlide(title='实验统计',layout='chart',core='original chart evidence')]
        return Outline(scenario='literature',page_target='short',slides=slides)

    def test_four_of_five_and_thirteen_pages_recovered_together(self):
        original=self.failing_outline();before=original.model_dump()
        repaired,notes=repair_fixed_outline(original,5,11)
        self.assertEqual(len(repaired.slides),11)
        self.assertEqual(sum(s.layout=='illustration' and not s.figure for s in repaired.slides),5)
        self.assertEqual(original.model_dump(),before)
        cores='\n'.join(s.core for s in repaired.slides)
        needs='\n'.join(s.need for s in repaired.slides)
        for s in original.slides:
            self.assertIn(s.core,cores)
            if s.need:self.assertIn(s.need,needs)
            if s.layout in {'figureLeft','table','diagram','chart'}:
                self.assertIn(s.model_dump(),[v.model_dump() for v in repaired.slides])
        self.assertEqual(len(notes),2)

    def test_missing_image_converts_method_without_appending_a_page(self):
        o=Outline(scenario='literature',slides=[OutlineSlide(title='特征提取',core='feature core'),OutlineSlide(title='背景',core='background')])
        repaired,_=repair_fixed_outline(o,1,2)
        self.assertEqual(len(repaired.slides),2)
        self.assertEqual(repaired.slides[0].layout,'illustration')
        self.assertIn('feature core',repaired.slides[0].art_prompt)

    def test_protected_method_figure_gets_separate_concept_if_there_is_space(self):
        o=Outline(scenario='literature',slides=[OutlineSlide(title='模型结构',layout='figureLeft',figure='original.png',core='model core')])
        repaired,_=repair_fixed_outline(o,1,2)
        self.assertEqual(repaired.slides[0].figure,'original.png')
        self.assertEqual(repaired.slides[1].layout,'illustration')
        self.assertEqual(repaired.slides[1].core,'model core')

    def test_impossible_quotas_do_not_duplicate_topics_or_mutate_original(self):
        for slides in [[OutlineSlide(title='模型结构',core='only one topic')],
                       [OutlineSlide(title='模型结构',layout='figureLeft',figure='p.png',core='method'),OutlineSlide(title='结果',layout='chart',core='result')]]:
            o=Outline(scenario='literature',slides=slides);before=o.model_dump()
            self.assertIsNone(repair_fixed_outline(o,5,2))
            self.assertEqual(o.model_dump(),before)

    def test_duplicate_method_core_cannot_fill_multiple_images(self):
        o=Outline(scenario='literature',slides=[OutlineSlide(title='方法原理',core='same topic'),OutlineSlide(title='模型结构',core='same topic')])
        self.assertIsNone(repair_fixed_outline(o,2,3))

    def test_method_result_pages_are_not_replaced_just_to_meet_quota(self):
        for title in ['模型消融分析','网络准确率评估','检测数据集','Transformer性能对比']:
            o=Outline(scenario='literature',slides=[OutlineSlide(title=title,core='critical result evidence')])
            self.assertIsNone(repair_fixed_outline(o,1,2))

    def test_different_sections_are_not_arbitrarily_merged(self):
        o=Outline(scenario='literature',slides=[OutlineSlide(title='方法',layout='illustration',art_prompt='Modules',core='method'),
              OutlineSlide(title='背景',section='背景',core='background'),OutlineSlide(title='讨论',section='讨论',core='discussion')])
        self.assertIsNone(repair_fixed_outline(o,1,2))

    def test_existing_excess_concepts_and_closed_mode_are_not_reinterpreted(self):
        o=self.failing_outline()
        self.assertIsNone(repair_fixed_outline(o,0,11))
        self.assertIsNone(repair_fixed_outline(o,3,11))

    def test_api_repeated_bad_model_output_recovers_exact_five_and_eleven(self):
        client=TestClient(app)
        uid=client.post('/api/ppt/upload',files={'files':('joint.txt',('original method and background evidence. '*15).encode(),'text/plain')}).json()['upload_id']
        original=self.failing_outline()
        # This API fixture uses no selected images; keep a protected result chart.
        original.slides[9].figure='';original.slides[9].layout='chart'
        with patch.object(config,'get_llm_cfg',return_value={'base_url':'mock','api_key':'fake'}),patch.object(pipeline,'_digest_source',new=AsyncMock(return_value={})),patch.object(llm_client,'chat',new=AsyncMock(return_value=original.model_dump_json())) as model:
            response=client.post('/api/ppt/outline',json={'upload_id':uid,'illustration_limit':5,'page_target':'short','image_selection':'manual'})
        self.assertEqual(response.status_code,200,response.text)
        body=response.json();o=body['outline']
        self.assertEqual(len(o['slides']),11)
        self.assertEqual(sum(s['layout']=='illustration' for s in o['slides']),5)
        self.assertEqual(o['illustration_limit'],5)
        self.assertEqual(next(s for s in o['slides'] if s['title']==original.slides[10].title)['layout'],'table')
        self.assertTrue(body['warnings'])
        self.assertEqual(model.await_count,3)
        prompt=model.call_args.args[0][0]['content']
        self.assertIn('已有概念',prompt)
        self.assertIn('其余内容最多6页',prompt)
        self.assertIn('不能额外叠加',prompt)
        draft=ppt._read_json(ppt._draft_path(body['outline_id']))
        self.assertEqual(draft['outline']['slides'],o['slides'])

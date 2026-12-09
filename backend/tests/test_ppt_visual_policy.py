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
from backend.pptgen.spec import Outline, OutlineSlide, DeckSpec, DeckSlide
from backend.pptgen.visual_policy import auto_budget, improve_visuals


class VisualPolicyTests(unittest.TestCase):
    def originals(self,count):
        return [{'file':f'original-{i}.png','source':'paper.txt','figure_number':str(i+1),
                 'caption':f'CNN feature module {i}','kind':'paper_figure','width':400,'height':300} for i in range(count)]

    def outline(self,concepts=1,paper=0,methods=6):
        slides=[OutlineSlide(title=f'概念{i}',layout='illustration',core=f'concept{i}',art_prompt='Modules') for i in range(concepts)]
        slides.extend(OutlineSlide(title=f'原图{i}',layout='figureLeft',figure=f'original-{i}.png',core='paper evidence') for i in range(paper))
        slides.extend(OutlineSlide(title=f'模型原理{i}',core=f'特征提取模块连接预测模块，主题{i}') for i in range(methods))
        return Outline(scenario='literature',slides=slides,illustration_mode='auto',illustration_limit=10)

    def test_rich_and_scarce_originals_choose_different_auto_caps(self):
        self.assertEqual(auto_budget(self.originals(4)),3)
        self.assertEqual(auto_budget(self.originals(1)),10)
        self.assertEqual(auto_budget([]),10)

    def test_parent_and_matching_manual_screenshots_do_not_inflate_supply(self):
        images=self.originals(2)
        images += [{**images[0],'file':'manual.png','source_document':'paper.txt','kind':'manual_image'}]
        images += [{'file':'parent.png'}, {'file':'panel.png','parent_figure':'parent.png'}]
        self.assertEqual(auto_budget(images),10)

    def test_legacy_coverage_target_is_ignored_in_outline_schema(self):
        saved=self.outline().model_dump();saved['visual_coverage_target']=.7
        self.assertNotIn('visual_coverage_target',Outline(**saved).model_dump())

    def test_rich_originals_do_not_force_extra_visuals(self):
        o=self.outline(concepts=3,paper=1,methods=4)
        repaired,_=improve_visuals(o,[], 'auto',3)
        self.assertEqual(sum(s.layout=='illustration' for s in repaired.slides),3)
        self.assertFalse(any(s.layout=='diagram' for s in repaired.slides))
        self.assertEqual(repaired.model_dump(),o.model_dump())
        self.assertEqual(repaired.slides[3].figure,'original-0.png')

    def test_scarce_originals_do_not_force_more_ai_or_change_text_pages(self):
        o=self.outline(concepts=1,methods=7)
        repaired,_=improve_visuals(o,[],'auto',10)
        count=sum(s.layout=='illustration' for s in repaired.slides)
        self.assertEqual(count,1)
        self.assertEqual(repaired.model_dump(),o.model_dump())

    def test_fixed_quantity_does_not_force_diagrams(self):
        o=self.outline(concepts=2,paper=1,methods=5)
        repaired,_=improve_visuals(o,[],'manual',2)
        self.assertEqual(sum(s.layout=='illustration' for s in repaired.slides),2)
        self.assertEqual(repaired.model_dump(),o.model_dump())

    def test_auto_excess_is_redrawn_as_supported_diagram_not_extra_paid_image(self):
        o=self.outline(concepts=4,paper=4,methods=0)
        o.slides[3].title='模型框架';o.slides[3].core='特征提取模块连接预测模块'
        repaired,_=improve_visuals(o,[],'auto',3)
        self.assertEqual(sum(s.layout=='illustration' for s in repaired.slides),3)
        self.assertEqual(repaired.slides[3].layout,'diagram')
        self.assertEqual(sum(bool(s.figure) for s in repaired.slides),4)

    def test_repeated_method_core_is_not_used_to_generate_duplicate_images(self):
        o=self.outline(concepts=1,methods=6)
        for s in o.slides:s.core='同一特征提取模块连接预测模块'
        repaired,_=improve_visuals(o,[],'auto',10)
        self.assertEqual(sum(s.layout=='illustration' for s in repaired.slides),1)
        self.assertEqual(repaired.model_dump(),o.model_dump())

    def test_explicit_selected_original_matching_precedes_ai(self):
        o=self.outline(concepts=1,methods=5);o.slides[1].title='CNN模型'
        repaired,_=improve_visuals(o,self.originals(1),'auto',10)
        self.assertEqual(repaired.slides[1].figure,'original-0.png')
        self.assertEqual(repaired.slides[1].layout,'figureLeft')
        self.assertFalse(any(s.figure=='unselected.png' for s in repaired.slides))

    def test_prompt_does_not_require_visual_ratio_or_change_deck_length(self):
        from backend.llm.prompts import PPT_VISUAL_POLICY_NOTE
        prompt=PPT_VISUAL_POLICY_NOTE.format(original_count=4,concept_rule='Auto1～3张')
        self.assertNotIn('70%',prompt)
        self.assertIn('不为凑图改变篇幅',prompt)

    def test_auto_api_keeps_originals_and_saves_three_cap(self):
        client=TestClient(app)
        uid=client.post('/api/ppt/upload',files={'files':('paper.txt',('CNN feature modules are used in the paper. '*20).encode(),'text/plain')}).json()['upload_id']
        root=ppt._upload_dir(uid);assets=root/'assets_extracted';assets.mkdir(exist_ok=True)
        images=self.originals(4)
        for im in images:(assets/im['file']).write_bytes(b'fixture')
        ppt._atomic_write_json(root/'figure-manifest.json',{'images':images})
        # Reproduce the reported 14 total pages with only 6 visual pages.
        o=self.outline(concepts=1,paper=4,methods=6);o.sections=['方法']
        for s in o.slides:s.section='方法'
        chat=AsyncMock(return_value=o.model_dump_json())
        with patch.object(config,'get_llm_cfg',return_value={'base_url':'mock','api_key':'fake'}),patch.object(pipeline,'_digest_source',new=AsyncMock(return_value={})),patch.object(llm_client,'chat',new=chat):
            r=client.post('/api/ppt/outline',json={'upload_id':uid,'page_target':'short','illustration_limit':'auto'})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['outline']['illustration_limit'],3)
        self.assertEqual(r.json()['asset_summary']['pages_with_figures'],4)
        self.assertEqual(len(r.json()['outline']['slides']),11)
        self.assertEqual(sum(s['layout']=='illustration' for s in r.json()['outline']['slides']),1)
        self.assertNotIn('visual_coverage_target',r.json()['outline'])
        self.assertFalse(any('含图' in w or '70%' in w for w in r.json()['warnings']))
        chat.assert_awaited_once()

    def test_legacy_draft_with_low_visual_ratio_can_start_generation(self):
        oid='ee123456789a';client=TestClient(app)
        saved=self.outline(concepts=1,methods=5).model_dump();saved['visual_coverage_target']=.7
        ppt._atomic_write_json(ppt._draft_path(oid),{'outline':saved,'source_texts':[['p.txt','evidence '*100]]})
        with patch.object(config,'get_image_gen_cfg',return_value={'base_url':'mock','api_key':'fake','model':'mock'}),patch.object(pipeline,'run_generation',new=AsyncMock()) as run:
            r=client.post('/api/ppt/generate',json={'outline_id':oid,'outline':saved})
        self.assertEqual(r.status_code,200,r.text)
        run.assert_awaited_once()
        self.assertNotIn('visual_coverage_target',run.call_args.args[1].model_dump())
        pipeline.JOBS.pop(r.json()['id'],None)

    def test_low_visual_ratio_does_not_bypass_fixed_quantity_guard(self):
        oid='ee123456789b';client=TestClient(app)
        saved=self.outline(concepts=1,methods=5).model_dump()
        saved.update(illustration_mode='manual',illustration_limit=3,visual_coverage_target=.7)
        ppt._atomic_write_json(ppt._draft_path(oid),{'outline':saved,'source_texts':[['p.txt','evidence '*100]]})
        with patch.object(config,'get_image_gen_cfg') as cfg:
            r=client.post('/api/ppt/generate',json={'outline_id':oid,'outline':saved})
        self.assertEqual(r.status_code,400,r.text)
        self.assertIn('固定生成3张',r.json()['detail']);cfg.assert_not_called()

    def test_sparse_visuals_survive_content_and_export_stages(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(pipeline,'_ppt_root',return_value=Path(temp)):
            pid='fixture-no-ratio';root=Path(temp)/pid;root.mkdir()
            o=Outline(**{**self.outline(concepts=1,methods=10).model_dump(),'visual_coverage_target':.7})
            async def image(pdir,index,prompt,title):
                assets=pdir/'assets';assets.mkdir(exist_ok=True)
                (assets/'concept.png').write_bytes(b'fixture');return 'concept.png'
            with patch.object(pipeline,'_digest_source',new=AsyncMock(return_value={})),patch.object(pipeline,'_fill_content',new=AsyncMock(return_value=[])),patch('backend.pptgen.illustrations.generate_illustration',new=image),patch.object(pipeline,'_run_node_renderer',side_effect=lambda spec,pdir: (pdir/'deck.pptx').write_bytes(b'synthetic-rendered-deck')) as render,patch.object(pipeline,'detect_tools',return_value={}),patch.object(pipeline,'_render_previews',return_value=None),patch.object(pipeline,'_run_qa',return_value=({'issues':[]},[])):
                asyncio.run(pipeline.run_generation(pid,o,[('paper.txt','source evidence '*100)],memories_text='（无）'))
            meta=json.loads((root/'meta.json').read_text(encoding='utf-8'))
            self.assertEqual(meta['status'],'done',meta)
            self.assertEqual(meta['generated_illustrations'],1)
            self.assertEqual(meta['page_count'],13)
            render.assert_called_once()
            self.assertEqual(pipeline.JOBS.pop(pid)['pct'],100)

    def test_partial_image_completion_progress_and_note_only_disclosure(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(pipeline,'_ppt_root',return_value=Path(temp)):
            root=Path(temp)/'fixture';(root/'assets').mkdir(parents=True);(root/'assets'/'concept.png').write_bytes(b'fixture')
            spec=DeckSpec(scenario='literature',qa_profile='group-meeting',slides=[DeckSlide(layout='illustration',title='方法',art_prompt='Modules') for _ in range(2)])
            with patch('backend.pptgen.illustrations.generate_illustration',new=AsyncMock(return_value='concept.png')),patch.object(pipeline,'set_stage') as stages:
                asyncio.run(pipeline._generate_concept_images('fixture',root,spec,2,'manual'))
            values=[call.args[2] for call in stages.call_args_list]
            self.assertEqual(values,sorted(values));self.assertEqual(values[-1],75)
            self.assertTrue(any('1/2' in c.args[3] for c in stages.call_args_list))
            for s in spec.slides:
                self.assertFalse('AI' in s.source+s.caption);self.assertIn('AI 生成',s.notes)

    def test_failure_retains_actual_stage_and_percentage(self):
        pipeline.set_stage('failed-fixture','art',70,'生成第二张')
        pipeline._fail('failed-fixture','provider failure')
        self.assertEqual(pipeline.JOBS['failed-fixture']['failed_stage'],'art')
        self.assertEqual(pipeline.JOBS['failed-fixture']['pct'],70)
        self.assertTrue(pipeline.JOBS['failed-fixture']['done'])
        pipeline.JOBS.pop('failed-fixture')

    def test_saved_failure_status_retains_progress_after_job_registry_cleared(self):
        pid='ppt-20261009-101500-fade';root=pipeline.presentation_dir(pid)
        pipeline._atomic_write_json(root/'meta.json',{'status':'failed','pct':68,'failed_stage':'art','error':'provider failure'})
        response=TestClient(app).get('/api/ppt/status/'+pid)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['pct'],68)
        self.assertEqual(response.json()['failed_stage'],'art')
        self.assertTrue(response.json()['done'])

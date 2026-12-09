import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from backend.api import ppt
from backend.pptgen import pipeline
from backend.pptgen.spec import DeckSlide, DeckSpec, Outline, OutlineSlide
from backend.tests import test_ppt_content_recovery as fixtures


class PptCheckpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.pid = 'checkpoint-test'
        self.directory = self.root / self.pid
        self.directory.mkdir()
        self.patch = patch.object(pipeline, '_ppt_root', return_value=self.root)
        self.patch.start()
        self.outline = Outline(scenario='literature', title='合成汇报', illustration_limit=0,
            slides=[OutlineSlide(title='数据', core='合成来源')])
        self.spec = DeckSpec(scenario='literature', qa_profile='group-meeting', title='合成汇报',
            slides=[DeckSlide(title='数据', bullets=['标注图像1200张'])])

    def tearDown(self):
        pipeline.JOBS.pop(self.pid, None)
        self.patch.stop(); self.temp.cleanup()

    def renderer(self, spec, directory):
        (directory/'deck.pptx').write_bytes(b'synthetic-pptx-not-an-office-fixture')

    def preview(self, directory, tools):
        result=directory/'montage.png'; result.write_bytes(b'synthetic-preview'); return result

    async def run_generation(self):
        await pipeline.run_generation(self.pid, self.outline, [('synthetic.txt','合成材料'*100)], memories_text='（无）')

    async def test_preview_failure_resumes_without_model_or_pptx_regeneration(self):
        prepare=AsyncMock(return_value=(self.spec, []))
        with patch.object(pipeline,'_prepare_generation',prepare), patch.object(pipeline,'_run_node_renderer',side_effect=self.renderer) as render, patch.object(pipeline,'detect_tools',return_value={}), patch.object(pipeline,'_render_previews',side_effect=OSError('synthetic conversion failure')):
            await self.run_generation()
        self.assertEqual(json.loads((self.directory/'meta.json').read_text(encoding='utf-8'))['status'],'failed')
        self.assertTrue(pipeline.list_presentations()[0]['can_resume'])
        original=(self.directory/'deck.pptx').read_bytes()
        pipeline.JOBS.pop(self.pid, None)  # simulate restart
        with patch.object(pipeline,'_prepare_generation',AsyncMock(side_effect=AssertionError('must not call model'))), patch.object(pipeline,'_run_node_renderer',side_effect=AssertionError('must reuse PPTX')), patch.object(pipeline,'detect_tools',return_value={}), patch.object(pipeline,'_render_previews',side_effect=self.preview), patch.object(pipeline,'_run_qa',return_value=({'issues':[]}, [])):
            await self.run_generation()
        self.assertEqual((self.directory/'deck.pptx').read_bytes(),original)
        self.assertEqual(json.loads((self.directory/'meta.json').read_text(encoding='utf-8'))['status'],'done')
        prepare.assert_awaited_once(); render.assert_called_once()

    async def test_qa_failure_only_repeats_qa_after_restart(self):
        with patch.object(pipeline,'_prepare_generation',AsyncMock(return_value=(self.spec,[]))), patch.object(pipeline,'_run_node_renderer',side_effect=self.renderer), patch.object(pipeline,'detect_tools',return_value={}), patch.object(pipeline,'_render_previews',side_effect=self.preview), patch.object(pipeline,'_run_qa',side_effect=OSError('synthetic qa failure')):
            await self.run_generation()
        pipeline.JOBS.pop(self.pid, None)
        with patch.object(pipeline,'_prepare_generation',AsyncMock(side_effect=AssertionError())), patch.object(pipeline,'_run_node_renderer',side_effect=AssertionError()), patch.object(pipeline,'detect_tools',return_value={}), patch.object(pipeline,'_render_previews',side_effect=AssertionError()), patch.object(pipeline,'_run_qa',return_value=({'issues':[]}, [])) as qa:
            await self.run_generation()
        qa.assert_called_once()
        self.assertEqual(json.loads((self.directory/'meta.json').read_text(encoding='utf-8'))['status'],'done')

    async def test_missing_or_corrupt_pptx_rebuilds_from_saved_content(self):
        with patch.object(pipeline,'_prepare_generation',AsyncMock(return_value=(self.spec,[]))), patch.object(pipeline,'_run_node_renderer',side_effect=self.renderer), patch.object(pipeline,'detect_tools',return_value={}), patch.object(pipeline,'_render_previews',side_effect=OSError('synthetic fail')):
            await self.run_generation()
        (self.directory/'deck.pptx').write_bytes(b'corrupt')
        with patch.object(pipeline,'_prepare_generation',AsyncMock(side_effect=AssertionError())), patch.object(pipeline,'_run_node_renderer',side_effect=self.renderer) as render, patch.object(pipeline,'detect_tools',return_value={}), patch.object(pipeline,'_render_previews',side_effect=self.preview), patch.object(pipeline,'_run_qa',return_value=({'issues':[]}, [])):
            await self.run_generation()
        render.assert_called_once()

    async def test_input_tampering_blocks_checkpoint_reuse(self):
        with patch.object(pipeline,'_prepare_generation',AsyncMock(return_value=(self.spec,[]))), patch.object(pipeline,'_run_node_renderer',side_effect=self.renderer), patch.object(pipeline,'detect_tools',return_value={}), patch.object(pipeline,'_render_previews',side_effect=OSError('synthetic fail')):
            await self.run_generation()
        path=self.directory/'generation-input.json'
        value=json.loads(path.read_text(encoding='utf-8'));value['source_texts']=[['changed','different']]
        pipeline._atomic_write_json(path,value)
        with patch.object(pipeline,'_prepare_generation',AsyncMock(side_effect=AssertionError())):
            await self.run_generation()
        self.assertIn('不匹配',json.loads((self.directory/'meta.json').read_text(encoding='utf-8'))['error'])

    async def test_duplicate_retry_returns_existing_running_task(self):
        pipeline._atomic_write_json(self.directory/'meta.json', {'status':'failed'})
        pipeline._atomic_write_json(self.directory/'generation-input.json', {'schema':1,'outline':self.outline.model_dump(),'source_texts':[['paper','source']]})
        runner=asyncio.create_task(asyncio.Event().wait())
        with patch.object(ppt,'_pres_dir',return_value=self.directory):
            ppt._GENERATION_TASKS[self.pid]=runner
            try:
                result=await ppt.retry_generation(self.pid)
                self.assertTrue(result['already_running'])
            finally:
                ppt._GENERATION_TASKS.pop(self.pid,None);runner.cancel()
                try: await runner
                except asyncio.CancelledError: pass

    async def test_old_task_cannot_claim_a_recoverable_checkpoint(self):
        with patch.object(ppt,'_pres_dir',return_value=self.directory):
            with self.assertRaises(HTTPException) as ctx: await ppt.retry_generation(self.pid)
            self.assertEqual(ctx.exception.status_code,409)

    async def test_real_preview_wrapper_does_not_swallow_converter_failure(self):
        with patch('backend.pptqa.render_preview.render', side_effect=OSError('synthetic conversion failure')):
            with self.assertRaisesRegex(RuntimeError,'PPTX已保留'):
                pipeline._render_previews(self.directory, {'soffice':'fixture','pdftoppm':'fixture'})

    async def test_verified_pages_survive_model_failure_and_restart(self):
        fixture=fixtures.ContentRecoveryTests()
        first=fixture.spec()
        with patch.object(pipeline,'_llm_json',AsyncMock(side_effect=[[fixture.item(0)], TimeoutError(), TimeoutError()])):
            with self.assertRaises(pipeline.ContentCheckError):
                await pipeline._fill_content(first, fixture.original, '', fixture.original, self.pid)
        second=fixture.spec()
        model=AsyncMock(return_value=[fixture.item(1)])
        with patch.object(pipeline,'_llm_json',model):
            await pipeline._fill_content(second, fixture.original, '', fixture.original, self.pid)
        model.assert_awaited_once()
        pending=model.call_args.args[0].split('## 待填充页面',1)[1].split('## 素材摘要',1)[0]
        self.assertNotIn('数据A',pending)
        self.assertEqual(second.slides[0].bullets,['标注图像1200张'])

    async def test_completed_concept_image_is_reused(self):
        spec=DeckSpec(scenario='literature',qa_profile='academic',slides=[DeckSlide(layout='illustration',title='结构',art_prompt='concept modules')])
        async def generate(directory,*args):
            (directory/'assets').mkdir(exist_ok=True)
            (directory/'assets/concept.png').write_bytes(b'synthetic-image')
            return 'concept.png'
        with patch('backend.pptgen.illustrations.generate_illustration',AsyncMock(side_effect=generate)) as image:
            await pipeline._generate_concept_images(self.pid,self.directory,spec,1,'manual')
            await pipeline._generate_concept_images(self.pid,self.directory,spec,1,'manual')
        image.assert_awaited_once()

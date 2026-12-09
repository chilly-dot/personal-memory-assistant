import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient
from backend.main import app
app.state.allow_legacy_test_access = True
from backend.pptgen import pipeline
from backend.pptgen.evidence import check_slide, resolve_evidence, evidence_catalog
from backend.pptgen.spec import DeckSlide, DeckSpec, Outline, OutlineSlide


class ContentRecoveryTests(unittest.TestCase):
    original = 'The benchmark contains 1200 labelled images. The accuracy is 90.0 percent.'

    def spec(self, count=2):
        return DeckSpec(scenario='literature', qa_profile='group-meeting',
                        slides=[DeckSlide(title=f'数据{chr(65+i)}') for i in range(count)])

    def item(self, idx, **updates):
        return {'idx': idx, 'title': f'数据{chr(65+idx)}', 'bullets': ['标注图像1200张'],
                'evidence': [self.original], **updates}

    def test_full_width_pdf_decimals_and_decimal_line_breaks_are_equivalent(self):
        original = '风电装机容量约为4．67亿千瓦，准确率为90\n．\n00%，样本为１２００张。'
        s = DeckSlide(title='论文指标', bullets=['容量4.67亿千瓦，准确率90.0%，样本1200张'], evidence=[original])
        self.assertEqual(check_slide(s, original), [])
        s.bullets = ['准确率99.9%']
        self.assertTrue(any('数字' in e for e in check_slide(s, original)))

    def test_evidence_id_case_and_whitespace_keep_server_owned_quotes(self):
        catalog = evidence_catalog(self.original)
        self.assertEqual(resolve_evidence({'evidence_ids': [' e000 ']}, catalog)['evidence'], [self.original])
        with self.assertRaises(ValueError):
            resolve_evidence({'evidence_ids': [{}]}, catalog)

    def test_only_failed_page_is_repaired_and_correct_page_is_retained(self):
        spec = self.spec()
        model = AsyncMock(side_effect=[
            [self.item(0), self.item(1, evidence=[])],
            [self.item(1)]])
        with patch.object(pipeline, '_llm_json', new=model):
            asyncio.run(pipeline._fill_content(spec, self.original, '', self.original))
        self.assertEqual(model.await_count, 2)
        second = model.call_args.args[0]
        pending = second.split('## 待填充页面', 1)[1].split('## 素材摘要', 1)[0]
        self.assertNotIn('数据A', pending)
        self.assertIn('数据B', pending)
        self.assertIn('缺少可在原文', second)
        self.assertNotIn('{{"', model.call_args_list[0].args[0])
        self.assertEqual(spec.slides[0].bullets, ['标注图像1200张'])

    def test_partial_and_reordered_responses_do_not_shift_content_to_other_pages(self):
        spec = self.spec(3)
        model = AsyncMock(side_effect=[[self.item(2), self.item(0)], [self.item(1)]])
        with patch.object(pipeline, '_llm_json', new=model):
            asyncio.run(pipeline._fill_content(spec, self.original, '', self.original))
        self.assertEqual([s.title for s in spec.slides], ['数据A', '数据B', '数据C'])
        self.assertEqual(model.await_count, 2)

    def test_long_verified_bullets_are_preserved_in_notes_and_fit_without_retry(self):
        spec = self.spec(1)
        long = '本文采用标注图像训练。' + '详细说明数据预处理和训练方案。' * 8
        model = AsyncMock(return_value=[self.item(0, bullets=[long, '标注图像1200张', '验证数据定义', '补充工作'])])
        with patch.object(pipeline, '_llm_json', new=model):
            asyncio.run(pipeline._fill_content(spec, self.original, '', self.original))
        model.assert_awaited_once()
        self.assertLessEqual(len(spec.slides[0].bullets), 3)
        self.assertLessEqual(len(spec.slides[0].bullets[0]), 65)
        self.assertIn(long, spec.slides[0].notes)
        self.assertIn('补充工作', spec.slides[0].notes)

    def test_invented_number_cannot_be_hidden_in_excess_bullets_or_notes(self):
        spec = self.spec(1)
        model = AsyncMock(return_value=[self.item(0, bullets=['标注图像', '验证样本', '训练数据', '准确率99.9%'])])
        with patch.object(pipeline, '_llm_json', new=model):
            with self.assertRaises(pipeline.ContentCheckError) as failure:
                asyncio.run(pipeline._fill_content(spec, self.original, '', self.original))
        self.assertEqual(failure.exception.report['pages'][0]['issues'][0]['category'], 'evidence')
        self.assertIn('99.9', str(failure.exception))

    def test_layout_failure_is_reported_as_layout_and_persisted(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(pipeline, '_ppt_root', return_value=Path(temp)):
            model = AsyncMock(return_value=[self.item(0, bullets=['没有可分句的连续文字' * 12])])
            with patch.object(pipeline, '_llm_json', new=model):
                with self.assertRaises(pipeline.ContentCheckError):
                    asyncio.run(pipeline._fill_content(self.spec(1), self.original, '', self.original, pid='fixture'))
            report = json.loads((Path(temp)/'fixture'/'content-report.json').read_text(encoding='utf-8'))
            self.assertEqual(report['pages'][0]['issues'][0]['category'], 'layout')
            self.assertEqual(report['pages'][0]['attempts'], 3)
            self.assertEqual(len(report['pages'][0]['history']), 3)

    def test_model_failure_has_request_reason_without_exposing_url_credentials(self):
        request = httpx.Request('POST', 'https://example.test?key=secret-fixture')
        error = httpx.HTTPStatusError('secret-fixture', request=request, response=httpx.Response(401))
        with patch.object(pipeline, '_llm_json', new=AsyncMock(side_effect=error)):
            with self.assertRaises(pipeline.ContentCheckError) as failure:
                asyncio.run(pipeline._fill_content(self.spec(1), self.original, '', self.original))
        self.assertIn('HTTP 401', str(failure.exception))
        self.assertNotIn('secret-fixture', json.dumps(failure.exception.report))
        self.assertNotIn('可靠证据', str(failure.exception))

    def test_wrong_field_types_are_reported_as_format(self):
        model = AsyncMock(return_value=[self.item(0, bullets={'body': 'bad type'})])
        with patch.object(pipeline, '_llm_json', new=model):
            with self.assertRaises(pipeline.ContentCheckError) as failure:
                asyncio.run(pipeline._fill_content(self.spec(1), self.original, '', self.original))
        self.assertEqual(failure.exception.report['pages'][0]['issues'][0]['category'], 'format')

    def test_chart_without_values_is_not_fabricated_and_is_reported_as_content(self):
        spec = self.spec(1); spec.slides[0].layout = 'chart'
        with patch.object(pipeline, '_llm_json', new=AsyncMock(return_value=[self.item(0)])):
            with self.assertRaises(pipeline.ContentCheckError) as failure:
                asyncio.run(pipeline._fill_content(spec, self.original, '', self.original))
        self.assertEqual(failure.exception.report['pages'][0]['issues'][0]['category'], 'content')

    def test_failure_records_survive_job_registry_loss_and_download(self):
        pid = 'ppt-20261009-150000-ef01'
        outline = Outline(scenario='literature', slides=[OutlineSlide(title='数据')])
        with patch.object(pipeline, '_digest_source', new=AsyncMock(return_value={})), patch.object(pipeline, '_llm_json', new=AsyncMock(side_effect=RuntimeError('offline'))):
            asyncio.run(pipeline.run_generation(pid, outline, [('paper.txt', self.original * 10)], memories_text='（无）'))
        status = pipeline.JOBS.pop(pid)
        self.assertEqual(status['failed_stage'], 'content')
        self.assertEqual(status['content_report']['pages'][0]['issues'][0]['category'], 'request')
        client = TestClient(app)
        response = client.get('/api/ppt/status/'+pid)
        self.assertEqual(response.json()['content_report'], status['content_report'])
        response = client.get('/api/ppt/file/'+pid+'/content-report.json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['failed'], 1)

    def test_duplicate_ids_never_overwrite_a_page(self):
        with patch.object(pipeline, '_llm_json', new=AsyncMock(return_value=[self.item(0), self.item(0)])):
            with self.assertRaises(pipeline.ContentCheckError) as failure:
                asyncio.run(pipeline._fill_content(self.spec(), self.original, '', self.original))
        self.assertEqual(failure.exception.report['passed'], 0)
        self.assertEqual(failure.exception.report['pages'][0]['issues'][0]['category'], 'format')

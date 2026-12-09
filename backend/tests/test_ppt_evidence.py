import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

if not os.environ.get('PM_DATA_DIR'):
    os.environ['PM_DATA_DIR'] = tempfile.mkdtemp(prefix='pm-evidence-')

from fastapi.testclient import TestClient
from backend.main import app
app.state.allow_legacy_test_access = True
from backend.pptgen import pipeline
from backend.pptgen.evidence import check_slide, evidence_catalog, resolve_evidence, fit_explanations
from backend.pptgen.figures import extract_pdf_figures
from backend.pptgen.spec import DeckSlide, DeckSpec, _normalize_chart


class EvidenceTests(unittest.TestCase):
    def test_long_explanation_is_preserved_in_notes_without_cutting_a_sentence(self):
        long = '首先说明方法如何使用物理先验。' + '补充解释相关机制和适用条件。' * 6
        value = fit_explanations({'cards': [{'head':'方法', 'body': long}]})
        self.assertLessEqual(len(value['cards'][0]['body']), 55)
        self.assertTrue(value['cards'][0]['body'].endswith('。'))
        self.assertIn(long, value['notes'])

    def test_model_selects_original_excerpts_instead_of_rewriting_quotes(self):
        original = 'The detector reached 55.8 mAP on the benchmark.'
        catalog = evidence_catalog(original)
        value = resolve_evidence({'evidence_ids': ['E000']}, catalog)
        self.assertEqual(value['evidence'], [original])
        with self.assertRaises(ValueError):
            resolve_evidence({'evidence_ids': ['E999']}, catalog)

    def test_invented_number_is_blocked(self):
        original = 'The detector reached 55.8 mAP on the benchmark.'
        slide = DeckSlide(title='实验结果', bullets=['mAP 为 99.9'], evidence=[original])
        self.assertTrue(any('数字' in p for p in check_slide(slide, original)))

    def test_fabricated_quote_is_blocked(self):
        slide = DeckSlide(title='结论', bullets=['准确率提升'], evidence=['The model improved accuracy substantially.'])
        self.assertTrue(check_slide(slide, 'The model failed to improve accuracy.'))

    def test_hyphenated_pdf_and_decimal_evidence(self):
        original = 'The classi-\nfication model reached 90.00 percent accuracy.'
        slide = DeckSlide(title='分类结果', bullets=['准确率为 90.0'],
                          evidence=['The classification model reached 90.00 percent accuracy.'])
        self.assertEqual(check_slide(slide, original), [])

    def test_invalid_chart_is_never_padded_with_zero(self):
        for values in [[1], [1, None], [1, float('nan')], [1, True]]:
            self.assertIsNone(_normalize_chart({'categories': ['A', 'B'], 'series': [{'values': values}]}))

    def test_generation_failure_does_not_use_generic_fallback(self):
        spec = DeckSpec(scenario='literature', qa_profile='group-meeting',
                        slides=[DeckSlide(title='结果', bullets=['outline only'])])
        with patch.object(pipeline, '_llm_json', new=AsyncMock(side_effect=RuntimeError('offline'))):
            with self.assertRaisesRegex(RuntimeError, '文字模型调用失败'):
                asyncio.run(pipeline._fill_content(spec, 'digest', '', 'Source text with reliable observations.'))

    def test_missing_evidence_retries_and_corrected_batch_succeeds(self):
        original = 'The benchmark contains 1200 labelled images.'
        spec = DeckSpec(scenario='literature', qa_profile='group-meeting',
                        slides=[DeckSlide(title='数据', bullets=['images']), DeckSlide(title='数据定义')])
        bad = [{'title': '数据', 'bullets': ['图像数1200']}, {'title': '数据定义', 'bullets':['标注图像'], 'evidence':[original]}]
        good = [{'title': '数据', 'bullets': ['图像数1200'], 'evidence': [original]}, bad[1]]
        with patch.object(pipeline, '_llm_json', new=AsyncMock(side_effect=[bad, good])) as call:
            asyncio.run(pipeline._fill_content(spec, original, '', original))
            self.assertEqual(call.await_count, 2)
            self.assertEqual(spec.slides[0].bullets, ['图像数1200'])

    def test_only_unverified_page_is_omitted_with_explicit_notice(self):
        original = 'The benchmark contains 1200 labelled images.'
        spec = DeckSpec(scenario='literature', qa_profile='group-meeting', slides=[
            DeckSlide(title='数据'), DeckSlide(title='定义'), DeckSlide(title='错误推算')])
        batch = [{'title':'数据','bullets':['图像数1200'],'evidence':[original]},
                 {'title':'定义','bullets':['标注图像'],'evidence':[original]},
                 {'title':'错误推算','bullets':['准确率100%'],'evidence':[original]}]
        with patch.object(pipeline, '_llm_json', new=AsyncMock(return_value=batch)):
            notices = asyncio.run(pipeline._fill_content(spec, original, '', original))
        self.assertEqual(len(spec.slides), 2)
        self.assertTrue(any('错误推算' in n and '省略' in n for n in notices))

    def test_title_only_and_old_drafts_are_rejected(self):
        client = TestClient(app)
        self.assertEqual(client.post('/api/ppt/outline', json={'title_hint': 'SAR'}).status_code, 400)
        draft_dir = Path(os.environ['PM_DATA_DIR']) / 'presentations' / '_drafts'
        draft_dir.mkdir(parents=True, exist_ok=True)
        (draft_dir / '123456789abc.json').write_text(json.dumps({'source_texts': []}), encoding='utf8')
        r = client.post('/api/ppt/generate', json={'outline_id': '123456789abc',
            'outline': {'scenario': 'literature', 'slides': [{'title': '幻觉内容'}]}})
        self.assertEqual(r.status_code, 400)

    def test_full_vector_figure_caption_and_unique_multi_paper_names(self):
        import fitz
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            figures = []
            for name in ['one.pdf', 'two.pdf']:
                doc = fitz.open()
                page = doc.new_page()
                page.draw_rect(fitz.Rect(35, 50, 550, 180))
                page.insert_text((45, 90), name + ' vector diagram', fontsize=14)
                page.insert_text((35, 210), 'Fig. 1: An original vector figure.', fontsize=10)
                doc.save(root / name)
                doc.close()
                figures += extract_pdf_figures(root / name, root / 'assets')
            self.assertEqual(len(figures), 2)
            self.assertNotEqual(figures[0]['file'], figures[1]['file'])
            self.assertEqual(figures[0]['source'], 'one.pdf')
            self.assertIn('original vector figure', figures[0]['caption'])
            self.assertTrue((root / 'assets' / figures[0]['file']).exists())

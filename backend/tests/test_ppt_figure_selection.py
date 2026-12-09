"""Regressions for the extracted-but-not-selected production report."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

if not os.environ.get('PM_DATA_DIR'):
    os.environ['PM_DATA_DIR'] = tempfile.mkdtemp(prefix='pm-ppt-selection-')

from fastapi.testclient import TestClient
from PIL import Image
from backend.main import app
app.state.allow_legacy_test_access = True
from backend.api import ppt as api
from backend.config import config
from backend.llm.client import llm_client


class FigureSelectionTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        r = self.client.post('/api/ppt/upload', files={'files': (
            'paper.md', ('Detection uses learned features. ' * 40).encode(), 'text/markdown')})
        self.uid = r.json()['upload_id']
        self.root = api._upload_dir(self.uid)
        assets = self.root / 'assets_extracted'
        assets.mkdir()
        Image.new('RGB', (160, 100), 'white').save(assets / 'figure-1.png')
        self.image = {'file': 'figure-1.png', 'page': 2, 'source': 'paper.md',
                      'figure_number': '1', 'caption': 'Fig. 1: Detection uses learned features.',
                      'width': 160, 'height': 100, 'kind': 'paper_figure'}
        api._atomic_write_json(self.root / 'figure-manifest.json', {'images': [self.image]})

    def outline(self, figure='figure-1.png'):
        return {'title': 'Detection review', 'sections': ['Methods'], 'slides': [
            {'title': 'Detection', 'layout': 'bullets', 'section': 'Methods',
             'core': 'Learned features', 'figure': figure}]}

    def request(self, *, mode='auto', selected=None):
        with patch.object(config, 'get_llm_cfg', return_value={'base_url':'http://mock', 'api_key':'mock'}), \
             patch.object(api.pipeline, '_digest_source', new=AsyncMock(return_value={'topic':'Detection'})):
            return self.client.post('/api/ppt/outline', json={
                'upload_id': self.uid, 'image_selection': mode, 'selected_images': selected or []})

    def test_empty_legacy_selection_recovers_assets_and_persists_figures(self):
        with patch.object(llm_client, 'chat', new=AsyncMock(return_value=json.dumps(self.outline()))):
            r = self.request()
        self.assertEqual(r.status_code, 200, r.text)
        result = r.json()
        self.assertEqual(result['asset_summary'], {'available': 1, 'selected': 1, 'pages_with_figures': 1})
        self.assertEqual(result['outline']['slides'][0]['layout'], 'figureLeft')
        draft = api._read_json(api._draft_path(result['outline_id']))
        self.assertEqual(draft['assets'], ['figure-1.png'])
        self.assertEqual(draft['figure_manifest'][0]['figure_number'], '1')
        self.assertEqual(self.client.get(f'/api/ppt/upload_image/{self.uid}/figure-1.png').status_code, 200)

    def test_explicit_manual_empty_does_not_restore_cancelled_images(self):
        with patch.object(llm_client, 'chat', new=AsyncMock(return_value=json.dumps(self.outline('')))):
            r = self.request(mode='manual')
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['selected_images'], [])
        self.assertTrue(r.json()['warnings'])

    def test_none_mode_clears_uploaded_images_too(self):
        Image.new('RGB', (160, 100)).save(self.root / 'uploaded.png')
        with patch.object(llm_client, 'chat', new=AsyncMock(return_value=json.dumps(self.outline('')))):
            r = self.request(mode='none', selected=['figure-1.png'])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['selected_images'], [])

    def test_model_omission_retries_with_real_figure(self):
        with patch.object(llm_client, 'chat', new=AsyncMock(side_effect=[
                json.dumps(self.outline('')), json.dumps(self.outline())])) as call:
            r = self.request()
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(call.await_count, 2)
        self.assertEqual(r.json()['outline']['slides'][0]['figure'], 'figure-1.png')

    def test_repeated_model_omission_stops_before_export(self):
        with patch.object(llm_client, 'chat', new=AsyncMock(return_value=json.dumps(self.outline('')))):
            r = self.request()
        self.assertEqual(r.status_code, 422)
        self.assertIn('没有安排', r.json()['detail'])

    def test_invalid_selection_is_not_silently_discarded(self):
        r = self.request(mode='manual', selected=['invented.png'])
        self.assertEqual(r.status_code, 400)

    def test_catalogue_recovers_metadata_and_rejects_missing_batch(self):
        r = self.client.get(f'/api/ppt/upload_assets/{self.uid}')
        self.assertEqual(r.json()['extracted_images'][0]['figure_number'], '1')
        self.assertEqual(self.client.get('/api/ppt/upload_assets/000000000000').status_code, 404)

    def test_legacy_draft_with_available_but_unused_figures_is_blocked(self):
        oid = 'adadadadadad'
        api._atomic_write_json(api._draft_path(oid), {
            'upload_id': self.uid, 'source_texts': [('paper.md', 'Evidence source. ' * 40)], 'assets': []})
        r = self.client.post('/api/ppt/generate', json={'outline_id': oid,
            'outline': {'scenario': 'literature', 'title': 'Old', 'slides': [{'title': 'Old'}]}})
        self.assertEqual(r.status_code, 400)
        self.assertIn('旧大纲', r.json()['detail'])

    def test_tall_method_figure_is_replanned_as_matching_panel(self):
        panel = {**self.image, 'file':'figure-1-a.png','kind':'paper_panel',
                 'parent_figure':'figure-1.png','figure_number':'1(a)'}
        Image.new('RGB',(160,50)).save(self.root/'assets_extracted'/'figure-1-a.png')
        api._atomic_write_json(self.root/'figure-manifest.json',{'images':[self.image,panel]})
        with patch.object(llm_client,'chat',new=AsyncMock(side_effect=[
                json.dumps(self.outline()),json.dumps(self.outline('figure-1-a.png'))])) as call:
            r=self.request()
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(call.await_count,2)
        self.assertEqual(r.json()['outline']['slides'][0]['figure'],'figure-1-a.png')

    def test_total_page_budget_and_metadata_are_checked(self):
        oversized=self.outline(); oversized['slides']*=22
        corrected=self.outline(); corrected['paper_title']='A hallucinated paper title'
        with patch.object(llm_client,'chat',new=AsyncMock(side_effect=[
                json.dumps(oversized),json.dumps(corrected)])):
            r=self.request()
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(len(r.json()['outline']['slides']),1)
        self.assertEqual(r.json()['outline']['paper_title'],'')
        self.assertTrue(r.json()['warnings'])


if __name__ == '__main__':
    unittest.main()

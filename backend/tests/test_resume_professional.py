"""Resume structure, fact checks, rendering and persistence in an isolated data dir."""
import asyncio
import copy
import json
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

if not os.environ.get('PM_DATA_DIR'):
    os.environ['PM_DATA_DIR'] = tempfile.mkdtemp(prefix='pm-professional-test-')

from backend import memory  # noqa: E402,F401
from backend.api import resume  # noqa: E402
from backend import resumegen as gen  # noqa: E402


def fixture():
    return {'id': 1, 'projectName': '检索工具', 'role': '独立开发', 'briefIntroduction': '本地文档检索应用',
            'description': '独立开发检索工具，使用 FastAPI 实现检索接口。处理 200 条记录，响应时间为 80ms。',
            'startDate': '2025-04-01', 'endDate': '2025-07-31'}


def complete_fixture():
    p = fixture()
    p['blocks'] = gen.blocks_of(p)
    next(b for b in p['blocks'] if b['key'] == 'results')['text'] = '通过 200 条测试记录验证检索流程，响应时间为 80ms。'
    return p


class StructureTests(unittest.TestCase):
    def test_old_text_preserves_facts_and_sentences(self):
        p = fixture()
        blocks = gen.blocks_of(p)
        work = next(b for b in blocks if b['key'] == 'work')
        self.assertEqual(len(work['text'].splitlines()), 2)
        self.assertIn('200', work['text'])
        self.assertEqual(next(b for b in blocks if b['key'] == 'results')['text'], '')
        self.assertNotIn('blocks', p)

    def test_no_model_retains_original(self):
        p = fixture()
        before = copy.deepcopy(p)
        with patch('backend.resumegen.structure_project', wraps=gen.structure_project), patch.object(resume.config, 'get_llm_cfg', return_value={}):
            result = asyncio.run(gen.structure_project(p))
        self.assertEqual(p, before)
        self.assertIn('模型未配置', result['note'])
        self.assertIn('请补充实际成果或验证结果', result['missing'])

    def test_new_metrics_rejected(self):
        raw = {'blocks': [{'key': 'results', 'text': '性能提升 99%', 'evidence': ['处理 200 条记录']}]}
        result = gen.validate_suggestion(raw, fixture())
        self.assertEqual(next(b for b in result['blocks'] if b['key'] == 'results')['text'], '')
        self.assertTrue(result['warnings'])

    def test_percentage_units_cannot_be_added(self):
        raw = {'blocks': [{'key': 'results', 'text': '准确率为 80%', 'evidence': ['响应时间为 80ms']}]}
        self.assertTrue(gen.validate_suggestion(raw, fixture())['warnings'])

    def test_new_unit_and_technology_rejected(self):
        for text in ('处理 80GB 的文档', '使用 Redis 缓存检索结果'):
            raw = {'blocks': [{'key': 'results', 'text': text, 'evidence': ['使用 FastAPI 实现检索接口']}]}
            self.assertTrue(gen.validate_suggestion(raw, fixture())['warnings'])

    def test_false_quotes_rejected(self):
        raw = {'blocks': [{'key': 'stack', 'text': 'Redis', 'evidence': ['使用Redis实现缓存']}]}
        self.assertTrue(gen.validate_suggestion(raw, fixture())['warnings'])

    def test_ownership_cannot_be_invented(self):
        p = fixture(); p['role'] = ''; p['description'] = '参与检索接口开发，使用 FastAPI。'
        raw = {'blocks': [{'key': 'work', 'text': '独立开发全部后端模块', 'evidence': ['参与检索接口开发']}], 'role': '独立开发'}
        result = gen.validate_suggestion(raw, p)
        self.assertEqual(result['role'], '')
        self.assertTrue(result['warnings'])

    def test_locked_and_single_block(self):
        p = fixture(); p['blocks'] = gen.blocks_of(p); p['blocks'][1]['locked'] = True
        raw = {'blocks': [{'key': 'work', 'text': '更换全部工作', 'evidence': ['独立开发检索工具']},
                          {'key': 'stack', 'text': 'FastAPI', 'evidence': ['使用 FastAPI 实现检索接口']}], 'missing': []}
        result = gen.validate_suggestion(raw, p, 'stack')
        self.assertEqual(result['blocks'][1]['text'], p['blocks'][1]['text'])
        self.assertEqual(next(b for b in result['blocks'] if b['key'] == 'stack')['text'], 'FastAPI')
        self.assertTrue(next(b for b in result['blocks'] if b['key'] == 'stack')['evidence'])

    def test_invalid_model_output_falls_back(self):
        with patch.object(resume.config, 'get_llm_cfg', return_value={'base_url': 'https://invalid.local', 'api_key': 'test'}), patch.object(resume.llm_client, 'chat', new=AsyncMock(return_value='not json')):
            result = asyncio.run(gen.structure_project(fixture()))
        self.assertIn('未能生成', result['note'])

    def test_draft_preserves_original_and_source(self):
        p = fixture(); p['sources'] = [{'id': 'm1', 'title': '记录', 'text': p['description']}]
        with patch.object(resume.config, 'get_llm_cfg', return_value={}):
            result = asyncio.run(gen.structure_draft({'projects': [p]}))
        self.assertEqual(result['projects'], [])
        self.assertEqual(result['pendingProjects'][0]['originalDescription'], p['description'])
        self.assertEqual(result['pendingProjects'][0]['sources'], p['sources'])
        self.assertFalse(result['pendingProjects'][0]['included'])
        self.assertNotIn('blocks', p)

    def test_direction_and_stable_rank(self):
        items = [{'id': 1, 'projectName': '训练实验', 'description': '模型训练、评估、消融、预测算法。'}, {'id': 2, 'projectName': '应用开发', 'description': 'FastAPI 后端接口部署，检索数据库与测试。'}]
        self.assertEqual(gen.recommend_projects(items, 'ai-app')[0]['id'], 2)
        self.assertEqual(gen.recommend_projects(items, 'algorithm')[0]['id'], 1)
        self.assertEqual(len(gen.recommend_projects([{'id': i, 'projectName': str(i), 'description': '接口'} for i in range(5)])), 5)
        self.assertEqual(sum(r['selected'] for r in gen.recommend_projects([{'id': i, 'projectName': str(i)} for i in range(5)])), 0)
        self.assertEqual(sum(r['selected'] for r in gen.recommend_projects([{**complete_fixture(), 'id': i} for i in range(5)])), 3)


class RenderingTests(unittest.TestCase):
    def data(self):
        p = complete_fixture()
        return {'personalInfo': {'name': '测试人'}, 'projects': [p], 'sectionOrder': ['projects']}

    def test_html_escapes_material_instructions(self):
        data = self.data(); data['personalInfo']['name'] = '<script>alert(1)</script>'
        data['projects'][0]['blocks'][1]['text'] = '<img src="file:///private">'
        text = gen.render_html(data)
        self.assertNotIn('<script>', text)
        self.assertNotIn('<img', text)
        self.assertIn('&lt;script&gt;', text)
        self.assertIn('Content-Security-Policy', text)

    def test_hidden_projects_and_blocks_are_not_exported(self):
        data = self.data(); data['projects'][0]['blocks'][1]['visible'] = False
        self.assertNotIn('200', gen.render_html(data))
        data['projects'][0]['included'] = False
        self.assertNotIn('检索工具', gen.render_html(data))

    def test_native_text_pdf_endpoint(self):
        with patch('backend.resumegen.export_pdf', return_value=b'%PDF-1.7 mock'):
            response = asyncio.run(resume.export_resume_pdf(resume.PdfExportRequest(data=self.data(), variant='compact')))
        self.assertEqual(response.media_type, 'application/pdf')
        self.assertIn('filename*=', response.headers['content-disposition'])

    def test_missing_browser_has_actionable_error(self):
        with patch('backend.resumegen.find_browser', return_value=None):
            with self.assertRaisesRegex(RuntimeError, 'Microsoft Edge'):
                gen.export_pdf(self.data())

    def test_docx_structured_fields_and_exclusions(self):
        data = self.data(); data['projects'][0]['blocks'][1]['label'] = '个人贡献'
        excluded = fixture(); excluded['projectName'] = '不导出的项目'; excluded['included'] = False
        data['projects'].append(excluded)
        doc = resume._docx_build(data, {'professional': 'standard'})
        text = '\n'.join(p.text for p in doc.paragraphs)
        self.assertIn('个人贡献', text)
        self.assertNotIn('个人贡献：', text)
        self.assertIn('200 条', text)
        self.assertNotIn('不导出的项目', text)
        self.assertIn('2025.04', text)

    def test_structured_state_roundtrip(self):
        state = self.data(); state['career'] = {'direction': 'algorithm', 'jd': '模型训练'}
        result = asyncio.run(resume.put_resume_data(resume.ResumeDataIn(data=state)))
        got = asyncio.run(resume.get_resume_data(result['id']))
        self.assertEqual(got['data'], state)


if __name__ == '__main__':
    unittest.main()

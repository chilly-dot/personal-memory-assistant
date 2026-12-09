import asyncio
import copy
import unittest
from unittest.mock import patch
from fastapi import HTTPException

from backend.tests.test_resume_professional import complete_fixture
from backend import resumegen as gen
from backend.api import resume


class ResumeRefineTests(unittest.TestCase):
    def data(self):
        return {'personalInfo': {'name': '测试人'}, 'career': {'direction': 'ai-app', 'jd': '', 'pageMode': 'multi'}, 'projects': [complete_fixture()], 'sectionOrder': ['projects']}

    def test_requires_each_core_field_including_existing_projects(self):
        for key in ('role', 'work', 'results'):
            p = complete_fixture()
            if key == 'role': p['role'] = ''
            else: next(b for b in p['blocks'] if b['key'] == key)['text'] = ''
            self.assertTrue(gen.project_missing(p), key)
            self.assertNotIn('检索工具', gen.render_html({'projects': [p]}))

    def test_dates_model_versions_and_plans_are_not_results(self):
        p = complete_fixture()
        for text in ('2025.04-2025.07 完成 LSTM3D 模型', '交付可复现实验脚本与报告', '预计响应时间为 80ms', '目标准确率为 95%', '2025年完成项目'):
            next(b for b in p['blocks'] if b['key'] == 'results')['text'] = text
            self.assertTrue(gen.project_missing(p), text)

    def test_valid_metrics_with_units_are_eligible(self):
        p = complete_fixture()
        for text in ('测试集准确率为95%', '通过200条样本验证', '交付3个已验收模块', '评估集 MAE 为0.12'):
            next(b for b in p['blocks'] if b['key'] == 'results')['text'] = text
            self.assertEqual(gen.project_missing(p), [], text)

    def test_single_mode_keeps_verified_metrics_beyond_first_two_lines(self):
        data=self.data(); data['career']['pageMode']='single'
        next(b for b in data['projects'][0]['blocks'] if b['key']=='results')['text']='交付本地工具。\n完成实验报告。\n通过200条测试记录验证，响应时间80ms。'
        output=gen.prepare_output(data)
        self.assertEqual(gen.project_missing(output['projects'][0]),[])
        self.assertIn('80ms',gen.render_html(data))

    def test_hidden_required_blocks_are_pending(self):
        p = complete_fixture(); next(b for b in p['blocks'] if b['key'] == 'results')['visible'] = False
        self.assertTrue(gen.project_missing(p))

    def test_legacy_label_parsing_separates_heading_from_points(self):
        p = complete_fixture(); del p['blocks']
        p['description'] = '主要工作：\n本人设计检索接口。\n技术难题：\n解决并发写入冲突。\n结果：通过200条记录验证，响应80ms。\n技术栈：FastAPI'
        self.assertEqual(gen.project_missing(p), [])
        text = gen.render_html({'projects': [p]})
        self.assertIn('<h4>主要工作</h4><ul>', text)
        self.assertNotIn('<li>主要工作', text)
        self.assertIn('本人设计检索接口', text)

    def test_first_person_preserves_dates_ownership_and_objective_intro(self):
        self.assertEqual(gen.first_person('2024.3-2025.6，测试人以第一作者完成论文。', 'work', '测试人'), '2024.3-2025.6，本人以第一作者完成论文。')
        self.assertEqual(gen.first_person('参与检索模块开发。', 'work'), '本人参与检索模块开发。')
        self.assertEqual(gen.first_person('系统支持检索。', 'intro'), '系统支持检索。')
        self.assertEqual(gen.first_person('系统响应80ms。', 'results'), '本人验证：系统响应80ms。')

    def test_single_projection_keeps_raw_and_excludes_pending(self):
        data = self.data(); data['career']['pageMode'] = 'single'
        data['projects'] = [{**complete_fixture(), 'id': i, 'projectName': f'检索工具{i}'} for i in range(4)]
        bad = complete_fixture(); bad['role'] = ''; bad['projectName'] = '未完成项目'; data['projects'].insert(0,bad)
        before=copy.deepcopy(data); output=gen.prepare_output(data)
        self.assertEqual(data,before)
        self.assertEqual(len(output['projects']),4)
        data['career']['singleProjectCount']=3
        self.assertEqual(len(gen.prepare_output(data)['projects']),3)
        self.assertNotIn('未完成项目',str(output))
        self.assertEqual(len(gen.prepare_output({**data,'career':{'pageMode':'multi'}})['projects']),4)

    def test_one_page_ranking_matches_job_direction(self):
        data = self.data(); data['career']['pageMode']='single'; data['career']['direction']='algorithm'
        data['projects'] = [complete_fixture(), {**complete_fixture(),'id':2,'projectName':'模型训练评估消融预测算法','role':'独立训练评估'}, {**complete_fixture(),'id':3,'projectName':'接口部署数据库应用','role':'独立开发'}]
        self.assertEqual(gen.prepare_output(data)['projects'][0]['id'],2)

    def test_pdf_overflow_is_actionable_422(self):
        with patch('backend.resumegen.export_pdf',side_effect=ValueError('单页内容仍超过一页')):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(resume.export_resume_pdf(resume.PdfExportRequest(data=self.data())))
        self.assertEqual(caught.exception.status_code,422)

    def test_word_core_fields_and_font_geometry(self):
        data = self.data()
        doc = resume._docx_build(data,{'professional':'standard'})
        text='\n'.join(p.text for p in doc.paragraphs)
        self.assertIn('本人独立开发',text)
        self.assertIn('本人通过',text)
        heading=next(p for p in doc.paragraphs if p.text=='主要工作')
        self.assertEqual(heading.runs[0].font.size.pt,9)
        self.assertNotIn('w:numPr',heading._p.xml)
        bullets=[p for p in doc.paragraphs if 'w:numPr' in p._p.xml]
        self.assertTrue(bullets)
        self.assertEqual(bullets[0].paragraph_format.left_indent.pt,14.25)
        self.assertAlmostEqual(doc.sections[0].left_margin.pt,39)
        self.assertEqual(doc.styles['Normal'].font.size.pt,10.5)

    def test_docx_rejects_invalid_payload(self):
        with self.assertRaises(HTTPException):
            asyncio.run(resume.export_docx(resume.DocxExportRequest(data={'projects':'invalid'})))

    def test_memory_draft_places_incomplete_only_in_pending(self):
        data = self.data(); bad=complete_fixture(); bad['role']=''; data['projects'].append(bad)
        with patch.object(resume.config,'get_llm_cfg',return_value={}):
            draft=asyncio.run(gen.structure_draft(data))
        self.assertEqual(len(draft['projects']),1)
        self.assertEqual(len(draft['pendingProjects']),1)
        self.assertIn('范围',draft['pendingProjects'][0]['missing'][0])


if __name__ == '__main__': unittest.main()

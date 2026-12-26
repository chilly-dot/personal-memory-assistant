"""Reference exports, optional sections, entry-point defaults and old data safety."""
import asyncio
import copy
import unittest
from unittest.mock import AsyncMock, patch
from fastapi import HTTPException
from backend import resumegen, resume_docx, conversation_agent
from backend.api import resume
from backend.resume_layout import new_resume_defaults
from backend.tests import test_resume_appearance as appearance
from backend.tests.test_job_agent import task, materials
from backend.job_agent import resume_state
from backend.tests.plugin_fixtures import installed_features

setUpModule = installed_features('career')


def fixture():
    data = new_resume_defaults(appearance.ResumeAppearanceTests().data())
    data['resumeSetting']['currentTemplate'] = 'pro-reference'
    data['personalInfo'].update(birthDate='2004.06', hometown='示例城市', phone='13000000000', email='qa@example.invalid', wechat='qa-local')
    data['education'] = [{'school':'示例大学','major':'计算机科学','description':'专业排名：2/145\n英语水平：CET-6','startDate':'2022-09','endDate':'2026-06'}]
    data['honors'] = [{'honorName':'合成奖项','date':'2025','description':'仅供回归测试'}]
    data['customSections'] = [{'id':'open-source','title':'开源贡献','visible':True,'items':[{'title':'检索库维护','date':'2025.06','description':'修复边界输入问题\n补充使用说明'}]}]
    data['sectionOrder'] = ['education','projects','custom:open-source','honors']
    return data


def document_text(doc):
    def paragraphs(container):
        result = [p.text for p in container.paragraphs]
        for table in container.tables:
            for row in table.rows:
                for cell in row.cells: result.extend(paragraphs(cell))
        return result
    return '\n'.join(paragraphs(doc))


class ReferenceTests(unittest.TestCase):
    def test_exports_share_facts_photo_titles_and_order_without_mutation(self):
        data = fixture(); before = copy.deepcopy(data)
        html = resumegen.render_html(data); doc = resume_docx.build_professional(data,'reference'); text = document_text(doc)
        for value in ('出生年月','2004.06','示例城市','qa-local','专业排名','开源贡献','修复边界输入问题','项目概述','核心工作','项目成果'):
            self.assertIn(value,html); self.assertIn(value,text)
        self.assertLess(html.index('data-section="projects"'),html.index('data-section="custom:open-source"'))
        self.assertLess(text.index('项目经历'),text.index('开源贡献'))
        self.assertEqual(len(doc.inline_shapes),1)
        self.assertAlmostEqual(doc.inline_shapes[0].width/doc.inline_shapes[0].height,.75)
        self.assertEqual(data,before)

    def test_replacing_awards_and_hidden_facts_does_not_leak_to_exports(self):
        data = fixture(); data['sectionConfig'] = {'honors':{'visible':False}, 'custom:open-source':{'title':'科研实践'}}
        data['resumeSetting']['hiddenPersonalFields'] = ['birthDate','wechat']; data['resumeSetting']['singleShowAvatar'] = False
        for variant in ('reference','standard','project','compact'):
            html = resumegen.render_html(data,variant); doc = resume_docx.build_professional(data,variant); text = document_text(doc)
            self.assertNotIn('合成奖项',html); self.assertNotIn('合成奖项',text)
            self.assertIn('科研实践',html); self.assertIn('科研实践',text)
            self.assertNotIn('qa-local',html); self.assertNotIn('qa-local',text)
            self.assertEqual(len(doc.inline_shapes),0)
        self.assertNotIn('2004.06',resumegen.render_html(data))

    def test_reference_keeps_photo_in_multi_page_mode(self):
        data = fixture(); data['career']['pageMode'] = 'multi'
        self.assertIn('class="pro-avatar"',resumegen.render_html(data))
        self.assertEqual(len(resume_docx.build_professional(data,'reference').inline_shapes),1)
        self.assertNotIn('class="pro-avatar"',resumegen.render_html(data,'standard'))

    def test_old_state_stays_old_and_blank_sections_are_omitted(self):
        data = {'personalInfo':{'name':'旧简历'},'resumeSetting':{'currentTemplate':'pro-standard'},'sectionOrder':['projects']}
        before = copy.deepcopy(data)
        html = resumegen.render_html(data)
        self.assertIn('<article class="pro-resume pro-standard"',html); self.assertNotIn('<article class="pro-resume pro-reference',html)
        self.assertNotIn('<section ',html); self.assertEqual(data,before)
        data['resumeSetting']['currentTemplate'] = 'templateA'
        self.assertIn('<article class="pro-resume pro-standard"',resumegen.render_html(data))

    def test_titles_and_custom_text_are_escaped_and_duplicate_ids_render_once(self):
        data = fixture(); data['sectionConfig'] = {'custom:open-source':{'title':'<script>unsafe</script>'}}
        data['customSections'].append(copy.deepcopy(data['customSections'][0]))
        data['customSections'][-1]['items'][0]['title'] = '重复板块不应覆盖原文'
        html = resumegen.render_html(data)
        self.assertNotIn('<script>',html); self.assertIn('&lt;script&gt;',html)
        self.assertEqual(html.count('data-section="custom:open-source"'),1)
        self.assertNotIn('重复板块不应覆盖原文',html)

    def test_malformed_custom_sections_are_rejected(self):
        for data in ({'customSections':[{'items':'bad'}]},{'customSections':[{'items':[[]]}]}, {'sectionConfig':{'honors':True}}):
            with self.assertRaises(HTTPException): resume._validate_resume_payload(data)

    def test_new_defaults_and_job_agent_defaults(self):
        data = new_resume_defaults(); self.assertEqual(data['career']['pageMode'],'single')
        self.assertEqual(data['resumeSetting']['currentTemplate'],'pro-reference')
        t = task(); t['materials'] = materials(); state = resume_state(t)
        self.assertEqual(state['career']['pageMode'],'single'); self.assertEqual(state['resumeSetting']['currentTemplate'],'pro-reference')
        self.assertEqual(state['personalInfo']['applicationPosition'],'后端工程师')

    def test_manual_project_labels_and_block_order_survive_render_and_reopen(self):
        data = fixture(); project = data['projects'][0]
        project['blocks'] = list(reversed(project['blocks']))
        project['blocks'][0]['label'] = '个人验证'
        reordered = [b['key'] for b in project['blocks']]
        self.assertEqual([b['key'] for b in new_resume_defaults(data)['projects'][0]['blocks']],reordered)
        html = resumegen.render_html(data)
        self.assertLess(html.index('pro-block-results'),html.index('pro-block-work'))
        self.assertIn('个人验证',html)

    def test_memory_and_conversation_drafts_use_same_default(self):
        with patch('backend.memory.semantic_memory._items', []):
            draft = asyncio.run(resume.memory_draft(direction='algorithm',structure=False))['draft']
        self.assertEqual(draft['resumeSetting']['currentTemplate'],'pro-reference')
        self.assertEqual(draft['career']['direction'],'algorithm')
        t = {'id':'a'*32, 'input':{}, 'draft':None}
        with patch.object(resume,'memory_draft',new=AsyncMock(return_value={'draft':draft})), \
                patch('backend.resume_roles.llm_client.chat',AsyncMock(return_value='{"items":[],"gaps":[]}')):
            asyncio.run(conversation_agent.execute(t,'prepare_resume',{'direction':'algorithm','jd':'合成要求','title':'合成岗位'}))
        self.assertEqual(t['status'],'waiting_approval')
        t['draft']['selection']={'selected_ids':[]}
        asyncio.run(conversation_agent.execute(t,'commit_resume',{}))
        self.assertEqual(t['draft']['state']['resumeSetting']['currentTemplate'],'pro-reference')
        self.assertEqual(t['draft']['state']['personalInfo']['applicationPosition'],'合成岗位')

    def test_pdf_endpoint_infers_state_template_for_chat_export(self):
        data = fixture()
        with patch('backend.resumegen.export_pdf',return_value=b'%PDF-1.7 mock') as export:
            response = asyncio.run(resume.export_resume_pdf(resume.PdfExportRequest(data=data)))
        self.assertEqual(response.media_type,'application/pdf')
        self.assertIsNone(export.call_args.args[1])
        self.assertIn('pro-reference',resumegen.render_html(data,export.call_args.args[1]))

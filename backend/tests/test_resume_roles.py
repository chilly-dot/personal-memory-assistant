"""Role selection, grounded excerpts, account isolation and independent versions."""
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from docx import Document
from fastapi import HTTPException
from backend import resume_roles as roles, role_research, conversation_agent as agent
from backend.api import resume
from backend.runtime_paths import account_scope
from backend.tests.test_conversation_agent import task

TITLE = '合成学院实验室助管'
JD = '负责实验室日常值班、设备借用登记和学生活动协调；熟悉办公软件。'


def fixture():
    return {'personalInfo': {'name': '合成候选人', 'phone': '00000000000'}, 'education': [
        {'id': 1, 'school': '合成大学', 'degree': '硕士', 'major': '工程', 'startDate': '2025', 'endDate': '2028'}],
        'workExperience': [
            {'id': 2, 'company': '班级学生工作', 'position': '班委', 'description': '负责组织班级活动与同学沟通。'},
            {'id': 3, 'company': '实验室值班', 'position': '值班学生', 'description': '负责设备借用登记和实验室日常值班。'}],
        'projects': [
            {'id': 4, 'projectName': '无关推荐模型', 'role': '', 'description': '研究推荐算法和模型训练。'},
            {'id': 5, 'projectName': '实验室软件', 'description': '负责协调组员与设备登记。实现Python登记脚本。训练推荐模型。'}],
        'skills': [{'id': 6, 'skillName': 'Excel表格与办公软件'}], 'honors': [],
        'customSections': [{'id': 'student', 'title': '学生经历', 'visible': True, 'items': [
            {'title': '学生组织', 'date': '2025', 'description': '参与校园活动组织。'}]}],
        'career': {'pageMode': 'single'}}


def analysis(draft=None):
    draft = draft or fixture()
    items = []
    for row in roles.candidates_of(draft):
        status, section, quote = 'main', row['origin'], row['text']
        if row['id'] == 'workExperience:0': section, quote = 'custom:student', '负责组织班级活动与同学沟通。'
        if row['id'] == 'workExperience:1': section, quote = 'custom:lab', '负责设备借用登记和实验室日常值班。'
        if row['id'] == 'projects:0': status, quote = 'exclude', ''
        if row['id'] == 'projects:1': status, section, quote = 'support', 'custom:technical', '实现Python登记脚本。'
        if row['origin'] == 'custom': section, quote = 'custom:student', '参与校园活动组织。'
        items.append({'id': row['id'], 'status': status, 'section': section, 'quote': quote,
                      'reason': '无关技术项目排除' if status == 'exclude' else '与设备登记或学生协调职责相关'})
    return {'summary': '优先学生工作与实验室管理，技术能力作为补充。', 'items': items,
            'gaps': ['请补充真实实验室安全管理经历（如有）。']}


class RoleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patch = patch('backend.runtime_paths.ROOT_DATA_DIR', self.root); self.patch.start()
        self.scope = account_scope('role-alice'); self.scope.__enter__()

    async def asyncTearDown(self):
        self.scope.__exit__(None, None, None); self.patch.stop(); self.temp.cleanup()

    async def plan(self, *, draft=None, result=None, **kwargs):
        draft = draft or fixture()
        with patch.object(roles.llm_client, 'chat', AsyncMock(return_value=json.dumps(result or analysis(draft), ensure_ascii=False))):
            return await roles.create_plan(roles.PlanInput(title=TITLE, jd=JD, **kwargs), base=draft)

    def selection(self, plan):
        return roles.SelectionInput(selected_ids=[row['id'] for row in plan['candidates'] if row['status'] != 'exclude'])

    async def test_management_resume_needs_no_technical_project_or_metric(self):
        draft = fixture(); before = copy.deepcopy(draft); plan = await self.plan(draft=draft)
        with patch.object(roles, 'structure_draft', AsyncMock()) as structure:
            state = await roles.generate_plan(plan['id'], self.selection(plan))
        structure.assert_not_called(); self.assertEqual(draft, before)
        self.assertEqual(state['projects'], []); self.assertFalse(state['sectionConfig']['projects']['visible'])
        titles = [s['title'] for s in state['customSections']]
        self.assertIn('实验室管理经历', titles); self.assertIn('学生工作与组织经历', titles)
        self.assertIn('相关技术能力', titles)
        from backend.resumegen import render_html
        text = render_html(state)
        self.assertIn('设备借用登记', text); self.assertIn('Python登记脚本', text)
        self.assertNotIn('无关推荐模型', text); self.assertNotIn('训练推荐模型', text)
        self.assertNotIn('项目经历', text)
        doc = resume._docx_build(state, {})
        saved = io.BytesIO(); doc.save(saved); saved.seek(0)
        reopened = Document(saved)
        contents = '\n'.join(p.text for p in reopened.paragraphs)
        self.assertIn('实验室管理经历', contents); self.assertNotIn('无关推荐模型', contents)
        self.assertNotIn('项目经历', contents)

    async def test_user_can_remove_supplementary_technology_and_restore_exclusion(self):
        plan = await self.plan(); selection = self.selection(plan)
        selection.selected_ids.remove('projects:1')
        state = await roles.generate_plan(plan['id'], selection)
        self.assertNotIn('Python登记脚本', json.dumps(state, ensure_ascii=False))
        self.assertEqual(state['projects'], [])
        selection.selected_ids.append('projects:0')
        with patch.object(roles, 'structure_draft', AsyncMock(side_effect=lambda state, *_: state)):
            state = await roles.generate_plan(plan['id'], selection)
        self.assertEqual(state['projects'][0]['projectName'], '无关推荐模型')

    async def test_project_management_excerpt_does_not_import_technical_rest(self):
        raw = analysis(); item = next(v for v in raw['items'] if v['id'] == 'projects:1')
        item.update(status='main', section='custom:lab', quote='负责协调组员与设备登记。')
        plan = await self.plan(result=raw)
        state = await roles.generate_plan(plan['id'], self.selection(plan))
        content = json.dumps(state['customSections'], ensure_ascii=False)
        self.assertIn('负责协调组员与设备登记', content); self.assertNotIn('Python', content)

    async def test_missing_jd_waits_for_choice_and_does_not_guess(self):
        with patch.object(roles.llm_client, 'chat', AsyncMock()) as model:
            with self.assertRaisesRegex(ValueError, '补充岗位'):
                await roles.create_plan(roles.PlanInput(title=TITLE), base=fixture())
        model.assert_not_called()
        row = task('full')
        with patch.object(roles, 'create_plan', AsyncMock()) as create:
            result = await agent.execute(row, 'prepare_resume', {'title': TITLE, 'direction': 'ai-app', 'jd': ''})
        create.assert_not_called(); self.assertEqual(row['status'], 'waiting_input'); self.assertIn('联网调查', result['note'])

    async def test_research_requires_confirmation_and_preserves_sources(self):
        sources = [{'title': '合成公开岗位通知', 'url': 'https://example.edu/job', 'excerpt': JD,
                    'page_fetched': True, 'fetched_at': '2026-10-12T10:00:00+08:00'}]
        with patch.object(role_research, 'research_role', AsyncMock(return_value=(JD, sources))) as research, \
                patch.object(roles.llm_client, 'chat', AsyncMock(return_value=json.dumps(analysis(), ensure_ascii=False))):
            plan = await roles.create_plan(roles.PlanInput(title=TITLE, research=True), base=fixture())
        research.assert_awaited_once_with(TITLE)
        with self.assertRaisesRegex(ValueError, '核对调查'):
            await roles.generate_plan(plan['id'], self.selection(plan))
        selection = self.selection(plan); selection.confirmed_research = True
        state = await roles.generate_plan(plan['id'], selection)
        self.assertEqual(state['career']['researchSources'], sources)

    async def test_provided_jd_never_invokes_research(self):
        with patch.object(role_research, 'research_role', AsyncMock()) as research:
            await self.plan(research=True)
        research.assert_not_called()

    async def test_fabricated_quotes_types_and_unknown_ids_rejected(self):
        for field, value in [('quote', '管理1000台设备'), ('section', 'workExperience'), ('id', 'foreign'), ('status', 'all')]:
            raw = analysis(); row = next(v for v in raw['items'] if v['id'] == 'projects:1'); row[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError): await self.plan(result=raw)

    async def test_omitted_items_are_excluded_and_duplicates_rejected(self):
        raw = analysis(); raw['items'] = raw['items'][:1]
        plan = await self.plan(result=raw)
        self.assertTrue(all(row['status'] == 'exclude' for row in plan['candidates'][1:]))
        raw['items'].append(raw['items'][0])
        with self.assertRaises(ValueError): await self.plan(result=raw)

    async def test_plan_snapshot_user_edits_and_originals_are_preserved(self):
        draft = fixture(); draft['workExperience'][0]['description'] = '手工负责组织班级活动与同学沟通。'
        original = copy.deepcopy(draft); plan = await self.plan(draft=draft)
        draft['workExperience'][0]['description'] = '后来修改'
        raw = roles.load_plan(plan['id'])
        self.assertEqual(raw['draft'], original)
        self.assertIn('手工', next(row for row in raw['materials'] if row['id']=='workExperience:0')['text'])

    async def test_independent_version_retry_preserves_workshop_edits(self):
        plan = await self.plan(); selection = self.selection(plan)
        first = await roles.save_plan(plan['id'], selection)
        raw = resume._read_resume_file(resume._resume_file(first['resume_id']))
        raw['state']['personalInfo']['name'] = '手工修改'
        resume._atomic_write_json(resume._resume_file(first['resume_id']), raw)
        again = await roles.save_plan(plan['id'], selection)
        self.assertEqual(again['resume_id'], first['resume_id']); self.assertEqual(again['draft']['personalInfo']['name'], '手工修改')
        other = await self.plan(); other_saved = await roles.save_plan(other['id'], self.selection(other))
        self.assertNotEqual(first['resume_id'], other_saved['resume_id'])

    async def test_account_isolation_path_and_foreign_selection(self):
        plan = await self.plan()
        with account_scope('role-bob'), self.assertRaises(ValueError): roles.load_plan(plan['id'])
        with self.assertRaises(ValueError): roles.load_plan('../../outside')
        for keys in [['foreign'], ['education:0', 'education:0']]:
            with self.assertRaises(ValueError): await roles.generate_plan(plan['id'], roles.SelectionInput(selected_ids=keys))

    async def test_empty_selection_keeps_only_base_info_and_gaps(self):
        plan = await self.plan(); state = await roles.generate_plan(plan['id'], roles.SelectionInput(selected_ids=[]))
        self.assertEqual(state['personalInfo']['name'], '合成候选人'); self.assertEqual(state['projects'], [])
        self.assertEqual(state['customSections'], []); self.assertTrue(state['career']['gaps'])

    async def test_chat_full_access_still_stops_for_selection(self):
        plan = await self.plan(); row = task('full')
        with patch.object(roles, 'create_plan', AsyncMock(return_value=plan)):
            await agent.execute(row, 'prepare_resume', {'title': TITLE, 'jd': JD, 'direction': 'ai-app'})
        self.assertEqual(row['status'], 'waiting_approval'); self.assertEqual(row['draft']['kind'], 'resume_selection')
        with self.assertRaisesRegex(ValueError, '确认'): await agent.execute(row, 'commit_resume', {})
        row['draft']['selection'] = self.selection(plan).model_dump()
        result = await agent.execute(row, 'commit_resume', {})
        saved = resume._read_resume_file(resume._resume_file(result['resume_id']))['state']
        self.assertEqual(saved['projects'], []); self.assertTrue(saved['customSections'])

    async def test_current_materials_override_memory_and_keep_other_experiences(self):
        memory = fixture(); current = copy.deepcopy(memory)
        current['workExperience'][0]['description'] = '手工描述'
        merged = roles.merge_materials(memory, current)
        self.assertEqual(len(merged['workExperience']), 2); self.assertEqual(merged['workExperience'][0]['description'], '手工描述')
        self.assertEqual(len(merged['customSections']), 1)

    async def test_research_failure_does_not_fabricate_requirements(self):
        with patch.object(role_research, 'search_role', AsyncMock(return_value=[])):
            with self.assertRaisesRegex(ValueError, '没有找到'): await role_research.research_role(TITLE)
        with patch.object(role_research, 'search_role', AsyncMock(side_effect=ValueError('unsafe'))):
            with self.assertRaisesRegex(ValueError, '未完成'): await role_research.research_role(TITLE)

    async def test_research_blocks_local_urls_and_labels_snippets(self):
        for url in ['http://example.edu/job', 'https://user:password@example.edu', 'https://127.0.0.1/job']:
            with self.assertRaises(ValueError): await role_research.public_url(url)
        with patch.object(role_research, 'search_role', AsyncMock(return_value=[
                {'title':'合成通知','url':'https://example.edu/job','excerpt':JD,'page_fetched':False}])):
            jd, sources = await role_research.research_role(TITLE)
        self.assertIn('搜索摘要，未读取正文', jd); self.assertIn('尚未确认', jd); self.assertIn('fetched_at', sources[0])

    async def test_pending_projects_are_available_as_management_material(self):
        base = fixture(); base['pendingProjects'] = [base['projects'].pop()]
        plan = await self.plan(draft=base)
        self.assertEqual(len([row for row in plan['candidates'] if row['origin']=='projects']), 2)

    async def test_network_error_is_safe_and_no_plan_saved(self):
        import httpx
        with patch.object(roles.llm_client, 'chat', AsyncMock(side_effect=httpx.ConnectError('private-error'))):
            with self.assertRaisesRegex(ValueError, '检查文字模型'):
                await roles.create_plan(roles.PlanInput(title=TITLE, jd=JD), base=fixture())
        self.assertFalse((resume._resumes_dir() / '_plans').exists())

    async def test_management_materials_in_other_memory_category_are_available(self):
        from backend.tests.test_resume_api import _item
        with patch('backend.memory.semantic_memory._items', [_item('负责实验室值班与设备登记。', 'other', '实验室经历')]):
            draft = (await resume.memory_draft(structure=False))['draft']
        self.assertIn('设备登记', draft['customSections'][0]['items'][0]['description'])

    async def test_unrelated_search_results_are_not_job_requirements(self):
        self.assertFalse(role_research.relevant_result(TITLE, {'title':'虚拟实验室', 'excerpt':'提供科学课程在线实验平台'}))
        self.assertTrue(role_research.relevant_result(TITLE, {'title':'实验室助管招聘', 'excerpt':'岗位职责包括值班和登记'}))


class RoleEndpointTests(unittest.TestCase):
    # Reuse authentication/test-environment setup, without inheriting unrelated tests.
    from backend.tests.test_conversation_agent import EndpointTests as _Setup
    setUp = _Setup.setUp
    tearDown = _Setup.tearDown
    register = _Setup.register
    seed = _Setup.seed

    def create(self):
        with patch.object(resume, 'memory_draft', AsyncMock(return_value={'draft':fixture()})), \
                patch.object(roles.llm_client, 'chat', AsyncMock(return_value=json.dumps(analysis(), ensure_ascii=False))):
            response = self.client.post('/api/resume/role-plan', json={'title':TITLE,'jd':JD})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_plan_api_auth_account_isolation_invalid_material_and_confirmation(self):
        self.assertEqual(self.client.post('/api/resume/role-plan',json={'title':TITLE,'jd':JD}).status_code,401)
        self.register('RoleEndpointAlice'); plan=self.create()
        result=self.client.post('/api/resume/role-plan/'+plan['id']+'/generate', json={'selected_ids':['foreign']})
        self.assertEqual(result.status_code,422)
        self.assertEqual(self.client.post('/api/resume/role-plan',json={'title':TITLE,'jd':JD,'draft':{'projects':'bad'}}).status_code,400)
        self.assertEqual(self.client.post('/api/resume/role-plan',json={'title':TITLE}).status_code,422)
        self.register('RoleEndpointBob')
        self.assertEqual(self.client.get('/api/resume/role-plan/'+plan['id']).status_code,404)

    def test_chat_selection_validation_reject_and_confirm(self):
        from backend.api import conversation_agent as api
        account=self.register('RoleChat'); plan=self.create(); row=task('full')
        row.update(status='waiting_approval',pending={'tool':'commit_resume','arguments':{},'reason':'核对素材'},
                   draft={'kind':'resume_selection','name':TITLE,'plan':plan})
        base=self.seed(account,row)
        for draft in [None, {'selected_ids':['foreign']}, {'selected_ids':['education:0','education:0']}]:
            body={'approve':True}
            if draft is not None: body['draft']=draft
            with patch.object(api,'launch') as launch:
                self.assertEqual(self.client.post(base+'/approve',json=body).status_code,422)
                launch.assert_not_called()
        with patch.object(api,'launch') as launch:
            good=self.client.post(base+'/approve',json={'approve':True,'draft':{'selected_ids':['education:0']}})
            self.assertEqual(good.status_code,202); launch.assert_called_once()
            self.assertEqual(launch.call_args.args[1]['draft']['selection']['selected_ids'],['education:0'])
        with patch.object(api,'launch') as launch:
            rejected=self.client.post(base+'/approve',json={'approve':False})
            self.assertEqual(rejected.json()['status'],'paused'); launch.assert_not_called()
        with account_scope(account): self.assertFalse(resume._resume_file('r-chat-'+row['id']).exists())

    def test_job_plan_covers_all_sources_and_requires_review(self):
        from backend import job_agent as jobs
        from backend.tests.test_job_agent import task as job_task, materials
        account=self.register('RoleJob'); row=job_task(); row.update(status='completed',materials=materials(),verification={'passed':True})
        row['sources']['student']={'id':'student','category':'other','title':'学生协调经历',
                                  'text':'负责组织班级活动。','event_time':''}
        with account_scope(account):
            jobs.TaskStore().save(row); draft=jobs.resume_materials(row)
        raw=analysis(draft)
        for item in raw['items']:
            if item['id'].startswith('custom:'): item['quote']='负责组织班级活动。'
        base='/api/job-agent/tasks/'+row['id']
        self.assertEqual(self.client.post(base+'/resume',json={}).status_code,422)
        with patch.object(roles.llm_client,'chat',AsyncMock(return_value=json.dumps(raw,ensure_ascii=False))):
            result=self.client.post(base+'/resume-plan',json={})
        self.assertEqual(result.status_code,200,result.text); plan=result.json()
        self.assertIn('学生协调经历',[item['title'] for item in plan['candidates']])
        selected=[item['id'] for item in plan['candidates'] if item['origin']=='custom']
        saved=self.client.post(base+'/resume',json={'plan_id':plan['id'],'selected_ids':selected})
        self.assertEqual(saved.status_code,200,saved.text)
        data=self.client.get('/api/resume/data?id='+saved.json()['resume_id']).json()['data']
        self.assertEqual(data['projects'],[]);self.assertTrue(data['customSections'])
        foreign=self.create()
        self.assertEqual(self.client.post(base+'/resume',json={'plan_id':foreign['id'],'selected_ids':[]}).status_code,422)

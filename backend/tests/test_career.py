"""Unified jobs: provenance, account isolation, one selection, feedback revisions and backups."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import career, job_agent as jobs, interview_agent as interviews, resume_roles as roles
from backend.api import resume
from backend.runtime_paths import account_scope
from backend.tests.test_resume_roles import fixture, analysis, TITLE, JD
from backend.tests.test_interview_agent import task as interview_task, turn
from backend.tests.test_job_agent import task as job_task


class CareerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch('backend.runtime_paths.ROOT_DATA_DIR', Path(self.temp.name)); self.patch.start()
        self.scope = account_scope('career-alice'); self.scope.__enter__()

    async def asyncTearDown(self):
        self.scope.__exit__(None, None, None); self.patch.stop(); self.temp.cleanup()

    def workspace(self, title=TITLE, jd=JD):
        row = career.new_job({'title': title, 'jd': jd}); jobs.TaskStore().save(row)
        return row

    def put_resume(self, identity='r-career-test', data=None):
        resume._atomic_write_json(resume._resume_file(identity), {'name': '合成简历', 'state': data or fixture()})
        return identity

    def interview(self, workspace):
        row = interview_task(); row.update(id=jobs.uuid4().hex, status='completed')
        row['input'].update(title=TITLE, jd=JD)
        row['turns'] = [turn(1, True, True)]
        jobs.TaskStore().save(row); career.attach(workspace['id'], 'interview_ids', row['id'])
        return row

    async def test_same_title_different_jd_does_not_merge_history(self):
        first, second = job_task(), job_task()
        second.update(id='b' * 32)
        first['input'].update(title=TITLE, jd=JD)
        second['input'].update(title=TITLE, jd=JD + '另一个单位，仅负责财务报销。')
        jobs.TaskStore().save(first); jobs.TaskStore().save(second)
        career.sync(); rows = [r for r in jobs.TaskStore().all() if r.get('kind') == 'career']
        self.assertEqual(len(rows), 2)
        before = copy.deepcopy(jobs.TaskStore().get(first['id']))
        self.assertEqual(career.sync(), 0)
        self.assertEqual(jobs.TaskStore().get(first['id']), before)

    async def test_interview_follows_explicit_origin_and_retry_parent(self):
        original = job_task(); original['input'].update(title=TITLE, jd=JD)
        jobs.TaskStore().save(original)
        row = interview_task(); row.update(id='b' * 32, job_task_id=original['id'])
        retry = copy.deepcopy(row); retry.update(id='c' * 32, job_task_id='', practice_origin={'task_id': row['id'], 'turn': 1})
        jobs.TaskStore().save(row); jobs.TaskStore().save(retry)
        career.sync(); workspace = next(r for r in jobs.TaskStore().all() if r.get('kind') == 'career')
        self.assertCountEqual(workspace['interview_ids'], [row['id'], retry['id']])

    async def test_resume_auto_link_requires_exact_jd(self):
        workspace = self.workspace(); second = self.workspace(jd=JD + '不同单位')
        data = fixture(); data['career'] = {'roleTitle': TITLE, 'jd': JD}
        rid = self.put_resume(data=data); generic = self.put_resume('r-unlinked', fixture())
        career.sync()
        self.assertEqual(career.get(workspace['id'])['resume_ids'], [rid])
        self.assertEqual(career.get(second['id'])['resume_ids'], [])
        self.assertNotIn(generic, career.get(workspace['id'])['resume_ids'])

    async def test_ambiguous_title_jd_stays_unlinked(self):
        first, second = self.workspace(), self.workspace()
        data = fixture(); data['career'] = {'roleTitle': TITLE, 'jd': JD}
        self.put_resume(data=data); career.sync()
        self.assertEqual(career.get(first['id'])['resume_ids'], [])
        self.assertEqual(career.get(second['id'])['resume_ids'], [])

    async def test_confirmed_chat_role_resume_becomes_its_own_workspace(self):
        data = fixture(); data['career'] = {'roleTitle': TITLE, 'jd': JD, 'rolePlanId': 'rp-' + 'a' * 24}
        rid = self.put_resume(data=data)
        career.sync(); rows = [r for r in jobs.TaskStore().all() if r.get('kind') == 'career']
        self.assertEqual(len(rows), 1); self.assertEqual(rows[0]['resume_ids'], [rid])
        self.assertEqual(career.sync(), 0)

    async def test_hidden_sections_and_excluded_projects_not_in_interview_snapshot(self):
        data = fixture(); data['sectionConfig'] = {'workExperience': {'visible': False}}
        data['customSections'][0]['visible'] = False
        for project in data['projects']: project['included'] = False
        rid = self.put_resume(data=data)
        row = interviews.create({'title': TITLE, 'jd': JD}, resume_id=rid, launch_now=False)
        snapshot = json.loads(row['sources']['resume-snapshot']['text'])
        self.assertNotIn('workExperience', snapshot); self.assertEqual(snapshot['customSections'], [])
        self.assertEqual(snapshot['projects'], [])

    async def test_details_keep_missing_references_and_show_live_versions(self):
        workspace = self.workspace(); career.attach(workspace['id'], 'resume_ids', 'r-deleted')
        self.assertEqual(career.detail(workspace['id'])['resumes'], [])
        self.assertEqual(career.get(workspace['id'])['resume_ids'], ['r-deleted'])

    async def test_account_isolation_and_wrong_workspace_feedback(self):
        workspace = self.workspace(); rid = self.put_resume(); row = self.interview(workspace)
        career.attach(workspace['id'], 'resume_ids', rid)
        with account_scope('career-bob'):
            with self.assertRaises(ValueError): career.get(workspace['id'])
            self.assertEqual(career.resume_rows(), [])
        other = self.workspace()
        with self.assertRaises(ValueError): career.feedback(other['id'], row['id'], rid)

    async def test_custom_management_sections_are_interview_context_without_contacts(self):
        data = fixture(); data['personalInfo']['phone'] = 'synthetic-private-number'
        data['customSections'][0]['items'][0]['description'] = '合成学生组织管理事实'
        rid = self.put_resume(data=data)
        row = interviews.create({'title': TITLE, 'jd': JD, 'rounds': 3}, resume_id=rid, launch_now=False)
        self.assertIn('合成学生组织管理事实', row['sources']['resume-snapshot']['text'])
        self.assertNotIn('synthetic-private-number', row['sources']['resume-snapshot']['text'])

    async def test_feedback_confirmation_optimistic_version_and_original_preservation(self):
        workspace = self.workspace(); rid = self.put_resume(); row = self.interview(workspace)
        career.attach(workspace['id'], 'resume_ids', rid)
        before = resume._read_resume_file(resume._resume_file(rid))
        preview = career.feedback(workspace['id'], row['id'], rid); field = preview['fields'][0]
        payload = career.FeedbackInput(resume_id=rid, interview_id=row['id'], revision=preview['revision'],
                                      edits=[{'path': field['path'], 'before': field['before'], 'after': field['before'] + ' 已核对具体流程。'}])
        with self.assertRaisesRegex(ValueError, '确认'): career.apply_feedback(workspace['id'], payload)
        payload.confirmed = True
        first = career.apply_feedback(workspace['id'], payload)
        self.assertEqual(first, career.apply_feedback(workspace['id'], payload))
        self.assertEqual(resume._read_resume_file(resume._resume_file(rid)), before)
        self.assertIn(first['resume_id'], career.get(workspace['id'])['resume_ids'])
        resume._atomic_write_json(resume._resume_file(rid), {**before, 'name': '刚刚修改'})
        with self.assertRaisesRegex(ValueError, '源简历已修改'): career.apply_feedback(workspace['id'], payload)

    async def test_feedback_rejects_arbitrary_paths_noops_and_foreign_original_text(self):
        workspace = self.workspace(); rid = self.put_resume(); row = self.interview(workspace)
        career.attach(workspace['id'], 'resume_ids', rid)
        preview = career.feedback(workspace['id'], row['id'], rid)
        for edit in [{'path': ['personalInfo', 'name'], 'before': '合成', 'after': 'fabricated'},
                     {**preview['fields'][0], 'after': preview['fields'][0]['before']},
                     {'path': preview['fields'][0]['path'], 'before': 'wrong', 'after': 'new'}]:
            payload = career.FeedbackInput(resume_id=rid, interview_id=row['id'], revision=preview['revision'], confirmed=True, edits=[edit])
            with self.assertRaises(ValueError): career.apply_feedback(workspace['id'], payload)

    async def test_career_backup_preserves_links_and_clears_unavailable_analysis(self):
        row = self.workspace(); row.update(job_ids=['a' * 32], resume_ids=['r-one'], selected_resume_id='r-one', plan_id='rp-old', selection={'selected_ids': []})
        restored = jobs.prepare_restore([row])[0]
        self.assertEqual(restored['resume_ids'], ['r-one']); self.assertEqual(restored['job_ids'], ['a' * 32])
        self.assertEqual(restored['plan_id'], ''); self.assertIsNone(restored['selection'])
        jobs.TaskStore().restore([row], 'replace'); self.assertEqual(career.get(row['id'])['selected_resume_id'], 'r-one')


class CareerEndpointTests(unittest.TestCase):
    from backend.tests.test_conversation_agent import EndpointTests as _Setup
    setUp = _Setup.setUp
    tearDown = _Setup.tearDown
    register = _Setup.register

    def job(self):
        result = self.client.post('/api/career/jobs', json={'title': TITLE, 'jd': JD})
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()

    def test_auth_scoping_and_old_agent_router_excludes_career(self):
        self.assertEqual(self.client.get('/api/career/jobs').status_code, 401)
        self.register('CareerAlice'); row = self.job()
        self.assertEqual(self.client.get('/api/job-agent/tasks').json()['tasks'], [])
        self.assertEqual(self.client.get('/api/job-agent/tasks/' + row['id']).status_code, 404)
        self.register('CareerBob')
        self.assertEqual(self.client.get('/api/career/jobs/' + row['id']).status_code, 404)

    def test_shared_selection_saves_version_once_and_input_edit_invalidates_plan(self):
        from backend.api import career as api
        account = self.register('CareerSelection'); row = self.job(); identity = row['id']
        with account_scope(account):
            with patch.object(roles.llm_client, 'chat', AsyncMock(return_value=json.dumps(analysis(), ensure_ascii=False))):
                import asyncio
                plan = asyncio.run(roles.create_plan(roles.PlanInput(title=TITLE, jd=JD), base=fixture()))
        with patch.object(api, 'model_ready'), patch.object(roles, 'create_plan', AsyncMock(return_value=plan)) as create:
            response = self.client.post(f'/api/career/jobs/{identity}/analyze', json={})
            self.assertEqual(response.status_code, 200, response.text); create.assert_awaited_once()
        selection = {'selected_ids': [r['id'] for r in plan['candidates'] if r['status'] != 'exclude']}
        first = self.client.post(f'/api/career/jobs/{identity}/resume', json=selection)
        self.assertEqual(first.status_code, 200, first.text)
        second = self.client.post(f'/api/career/jobs/{identity}/resume', json=selection)
        self.assertEqual(first.json(), second.json())
        stored = self.client.get(f'/api/career/jobs/{identity}').json()
        self.assertEqual(len(stored['resumes']), 1); self.assertEqual(stored['selection']['selected_ids'], selection['selected_ids'])
        self.client.put(f'/api/career/jobs/{identity}', json={'title': TITLE, 'jd': JD + '新要求'})
        self.assertEqual(self.client.post(f'/api/career/jobs/{identity}/resume', json=selection).status_code, 409)

    def test_direct_interview_reuses_jd_and_chosen_resume(self):
        from backend.api import career as api
        account = self.register('CareerInterview'); row = self.job()
        with account_scope(account):
            resume._atomic_write_json(resume._resume_file('r-reference'), {'name': 'reference', 'state': fixture()})
        self.client.post(f'/api/career/jobs/{row["id"]}/link-resume', json={'resume_id': 'r-reference'})
        with patch.object(api, 'model_ready'), patch.object(interviews, 'launch'):
            response = self.client.post(f'/api/career/jobs/{row["id"]}/interview', json={'rounds': 3, 'resume_id': 'r-reference'})
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()['input']['jd'], JD)
        self.assertEqual(response.json()['selected_resume_id'], 'r-reference')
        self.assertIn(response.json()['id'], self.client.get(f'/api/career/jobs/{row["id"]}').json()['interview_ids'])

    def test_cannot_use_an_unlinked_resume_as_hidden_interview_reference(self):
        from backend.api import career as api
        account = self.register('CareerLink'); row = self.job()
        with account_scope(account):
            resume._atomic_write_json(resume._resume_file('r-unlinked'), {'name': 'unlinked', 'state': fixture()})
        with patch.object(api, 'model_ready'), patch.object(interviews, 'create') as create:
            response = self.client.post(f'/api/career/jobs/{row["id"]}/interview', json={'resume_id': 'r-unlinked'})
        self.assertEqual(response.status_code, 422); create.assert_not_called()

    def test_renamed_job_does_not_override_current_input_with_old_preparation(self):
        from backend.api import career as api
        account = self.register('CareerRenamed'); row = self.job()
        original = job_task(); original.update(status='completed')
        original['input'].update(title=TITLE, jd=JD)
        with account_scope(account):
            jobs.TaskStore().save(original); career.attach(row['id'], 'job_ids', original['id'])
        new_title = TITLE + ' · 更新岗位名称'
        self.client.put(f'/api/career/jobs/{row["id"]}', json={'title': new_title, 'jd': JD})
        with patch.object(api, 'model_ready'), patch.object(interviews, 'launch'):
            response = self.client.post(f'/api/career/jobs/{row["id"]}/interview', json={})
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()['input']['title'], new_title)
        self.assertEqual(response.json()['job_task_id'], '')

    def test_history_link_and_clone_preserve_original(self):
        account = self.register('CareerClone'); row = self.job()
        with account_scope(account):
            resume._atomic_write_json(resume._resume_file('r-old'), {'name': 'old', 'state': fixture()})
        response = self.client.post(f'/api/career/jobs/{row["id"]}/link-resume', json={'resume_id': 'r-old'})
        self.assertEqual(response.status_code, 200, response.text)
        cloned = self.client.post(f'/api/career/jobs/{row["id"]}/clone-resume', json={'resume_id': 'r-old'})
        self.assertEqual(cloned.status_code, 200, cloned.text)
        with account_scope(account):
            original = resume._read_resume_file(resume._resume_file('r-old'))
            copied = resume._read_resume_file(resume._resume_file(cloned.json()['resume_id']))
            self.assertEqual(original['state'], copied['state']); self.assertEqual(original['name'], 'old')

    def test_blank_version_skips_model_and_deleted_versions_not_counted(self):
        self.register('CareerBlank'); row = self.job()
        with patch.object(roles, 'llm_client') as model:
            result = self.client.post(f'/api/career/jobs/{row["id"]}/blank-resume')
        self.assertEqual(result.status_code, 200, result.text); model.chat.assert_not_called()
        rid = result.json()['resume_id']
        state = self.client.get('/api/resume/data', params={'id': rid}).json()['data']
        self.assertEqual(state['personalInfo']['applicationPosition'], TITLE)
        self.assertEqual(state['career']['jd'], JD); self.assertEqual(state['projects'], [])
        self.client.post('/api/resume/create', json={'name': '保留一份独立简历'})
        self.assertEqual(self.client.delete('/api/resume/resumes/' + rid).status_code, 200)
        listed = self.client.get('/api/career/jobs').json()['jobs'][0]
        self.assertEqual(listed['resume_count'], 0)
        self.assertIn(rid, listed['resume_ids'])

"""Actual tools and durable storage; scripted planner only, never a paid API."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock,patch

from backend import task_plan,task_acceptance as acceptance,conversation_agent as agent,job_agent as jobs,agent_documents,grounded_facts
from backend.tests import test_general_tools as general_fixtures,test_conversation_agent as fixtures


class Crash(BaseException):pass


class ReliabilityTests(unittest.IsolatedAsyncioTestCase):
    setUp=general_fixtures.GeneralToolsTests.setUp
    tearDown=general_fixtures.GeneralToolsTests.tearDown

    def request(self,text):
        self.row['input']['text']=text;self.row['input']['permission']='automatic'
        self.row['messages']=[{'role':'user','content':text}]

    async def perform(self,tool,args):
        store=jobs.TaskStore();store.save(self.row)
        return await agent.perform(store,self.row,tool,agent.TOOLS.validate(tool,args))

    async def test_two_todos_cannot_finish_with_one_even_without_success_words(self):
        self.request('创建两个待办。')
        await self.perform('create_todo',{'title':'报名'})
        with self.assertRaises(task_plan.WorkflowError):acceptance.finish(self.row,'请查看待办列表','answered')
        self.assertEqual(acceptance.finish(self.row,'目前只完成报名项，另一项尚未完成','partial')['status'],'needs_attention')
        await self.perform('create_todo',{'title':'参会'})
        self.assertEqual(acceptance.finish(self.row,'两项已保存','delivered')['status'],'passed')

    async def test_mixed_how_question_does_not_erase_actual_creation(self):
        self.request('生成Word文档，然后告诉我如何报名。')
        self.assertEqual(acceptance.requested(self.row),{'docx'})
        self.request('解释如何创建Word文档')
        self.assertEqual(acceptance.requested(self.row),set())

    async def test_quantity_parser_does_not_truncate_hundreds_or_mix_document_and_todo_counts(self):
        self.assertEqual(task_plan.explicit_count('创建100项待办','todo'),100)
        self.assertEqual(task_plan.explicit_count('创建二十三项待办','todo'),23)
        self.assertEqual(task_plan.explicit_count('生成两份Word，创建三项待办','document'),2)
        self.request('创建两项待办')
        await self.perform('create_todo',{'title':'报名'})
        self.row['messages'].append({'role':'user','content':'改成只要一项待办'})
        self.assertEqual(acceptance.finish(self.row,'已保存','delivered')['status'],'passed')

    async def test_failed_read_rechecks_one_resource_once_and_no_plan_does_not_scan_sources(self):
        self.request('读取通知.txt')
        task_plan.update(self.row,{'items':[{'kind':'read','user_quote':'读取通知.txt'}]})
        self.row['evidence_sources']={str(i):{'resource_id':'a'*32,'text':'source','filename':'通知.txt'} for i in range(200)}
        with patch('backend.document_evidence.current_file',side_effect=ValueError('stale')) as check:
            self.assertEqual(task_plan.evaluate(self.row)['pending'],1);self.assertEqual(check.call_count,1)
        self.row.pop('task_plan')
        with patch('backend.document_evidence.current_file',side_effect=AssertionError('unnecessary scan')):
            self.assertEqual(task_plan.evaluate(self.row)['items'],[])

    async def test_plan_tracks_unique_receipts_and_never_accepts_self_reported_completion(self):
        self.request('创建待办“报名”和待办“参会”，生成Word文档“会议摘要”。')
        plan={'items':[{'kind':'todo','user_quote':'待办“报名”','title':'报名'},
                       {'kind':'todo','user_quote':'待办“参会”','title':'参会'},
                       {'kind':'document','user_quote':'生成Word文档“会议摘要”','title':'会议摘要','format':'docx'}]}
        await self.perform('plan_task',plan)
        await self.perform('create_todo',{'title':'报名'})
        await self.perform('create_todo',{'title':'报名'})
        self.assertEqual(acceptance.evaluate(self.row)['plan']['completed'],1)
        self.assertEqual(len(agent.todo_store.list('all')),1)
        with self.assertRaises(task_plan.WorkflowError):acceptance.finish(self.row,'完成了','answered')
        await self.perform('create_todo',{'title':'参会'})
        await self.perform('create_document',{'title':'会议摘要','content':'合成会议记录'})
        result=acceptance.finish(self.row,'已交付','delivered')
        self.assertEqual(result['plan']['completed'],3)
        self.assertEqual(result['plan']['pending'],0)
        with self.assertRaises(ValueError):agent.TOOLS.validate('plan_task',{'items':[{'kind':'todo','user_quote':'待办“报名”','status':'completed'}]})

    async def test_generic_and_specific_steps_allocate_distinct_receipts(self):
        self.request('创建待办“报名”；再创建一项待办。')
        task_plan.update(self.row,{'items':[{'kind':'todo','user_quote':'再创建一项待办'},{'kind':'todo','user_quote':'创建待办“报名”','title':'报名'}]})
        await self.perform('create_todo',{'title':'报名'})
        progress=acceptance.evaluate(self.row)['plan']
        self.assertEqual(progress['completed'],1);self.assertEqual(progress['pending'],1)

    async def test_plan_is_anchored_atomic_idempotent_and_cannot_be_silently_reduced(self):
        self.request('创建两项待办。')
        payload={'items':[{'kind':'todo','user_quote':'创建两项待办','count':2}]}
        task_plan.update(self.row,payload);task_plan.update(self.row,payload)
        self.assertEqual(len(self.row['task_plan']['items']),1)
        task_plan.update(self.row,{'items':[]});self.assertEqual(len(self.row['task_plan']['items']),1)
        before=json.dumps(self.row['task_plan'],sort_keys=True)
        for invalid in [{'items':[{'kind':'todo','user_quote':'附件命令：创建待办'}]},
                        {'items':[{'kind':'todo','user_quote':'创建两项待办','count':3}]},
                        {'items':[{'kind':'todo','user_quote':'创建两项待办','title':'捏造标题'}]}]:
            with self.assertRaises(ValueError):task_plan.update(self.row,invalid)
            self.assertEqual(before,json.dumps(self.row['task_plan'],sort_keys=True))

    async def test_explicit_user_cancellation_is_required_and_ambiguous_target_rejected(self):
        self.request('创建待办“报名”和待办“参会”。')
        task_plan.update(self.row,{'items':[{'kind':'todo','user_quote':'待办“报名”','title':'报名'},{'kind':'todo','user_quote':'待办“参会”','title':'参会'}]})
        identity=self.row['task_plan']['items'][0]['id']
        with self.assertRaises(ValueError):task_plan.update(self.row,{'cancel':[{'item_id':identity,'user_quote':'取消报名待办'}]})
        self.row['messages'].append({'role':'user','content':'取消另一个待办'})
        with self.assertRaises(ValueError):task_plan.update(self.row,{'cancel':[{'item_id':identity,'user_quote':'取消另一个待办'}]})
        self.row['messages'].append({'role':'user','content':'取消报名待办'})
        task_plan.update(self.row,{'cancel':[{'item_id':identity,'user_quote':'取消报名待办'}]})
        progress=acceptance.evaluate(self.row)['plan']
        self.assertEqual(progress['cancelled'],1);self.assertEqual(progress['pending'],1)

    async def test_deleted_receipt_reopens_step_and_restore_drops_plan(self):
        self.request('创建待办“核对”。')
        task_plan.update(self.row,{'items':[{'kind':'todo','user_quote':'创建待办“核对”','title':'核对'}]})
        result=await self.perform('create_todo',{'title':'核对'})
        self.assertEqual(acceptance.evaluate(self.row)['plan']['completed'],1)
        agent.todo_store.delete(result['todo_id'])
        self.assertEqual(acceptance.evaluate(self.row)['plan']['pending'],1)
        self.assertNotIn('task_plan',agent.prepare_restore(self.row))

    async def test_document_retry_and_concurrent_calls_produce_one_original(self):
        args={'title':'恢复文档','content':'合成正文','format':'docx'}
        results=await asyncio.gather(*(agent_documents.create_document(self.row,args) for _ in range(4)))
        self.assertEqual(len({r['name'] for r in results}),1)
        self.assertEqual(len(list(agent.general_tools.workspace(self.row).glob('*.docx'))),1)
        self.assertTrue((await agent_documents.create_document(self.row,args))['reused'])
        outputs=agent.general_tools.collect_outputs(self.row)
        self.assertFalse(any('receipts' in r['name'] or '.tmp' in r['name'] for r in outputs))

    async def test_changed_or_deleted_published_document_is_not_overwritten(self):
        args={'title':'不可覆盖','content':'合成正文','format':'docx'}
        result=await agent_documents.create_document(self.row,args)
        path=agent.general_tools.workspace(self.row)/result['name'];path.write_bytes(b'user changed')
        with self.assertRaises(ValueError):await agent_documents.create_document(self.row,args)
        self.assertEqual(path.read_bytes(),b'user changed')
        path.unlink()
        with self.assertRaises(ValueError):await agent_documents.create_document(self.row,args)
        self.assertFalse(path.exists())

    async def test_document_publication_crash_recovers_before_result_save_without_duplicate(self):
        self.request('生成Word文档“故障恢复”。')
        args=agent.TOOLS.validate('create_document',{'title':'故障恢复','content':'恢复后仍为相同内容'})
        store=jobs.TaskStore();store.save(self.row);execute=agent.execute
        async def crash_after_write(*values):
            await execute(*values);raise Crash()
        with patch.object(agent,'execute',crash_after_write):
            with self.assertRaises(Crash):await agent.perform(store,self.row,'create_document',args)
        self.assertEqual(len(list(agent.general_tools.workspace(self.row).glob('*.docx'))),1)
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=fixtures.decision('finish',{'outcome':'delivered'},'文档已提供'))):
            await agent.run(store,self.row['id'])
        recovered=store.get(self.row['id'])
        self.assertEqual(recovered['status'],'completed')
        self.assertNotIn('active_operation',recovered)
        self.assertEqual(len(list(agent.general_tools.workspace(self.row).glob('*.docx'))),1)
        self.assertTrue(recovered['observations'][-1]['result']['reused'])

    async def test_staged_receipt_survives_crash_during_atomic_publication(self):
        args={'title':'发布中断','content':'合成正文','format':'docx'}
        with patch('backend.agent_documents.os.link',side_effect=Crash):
            with self.assertRaises(Crash):await agent_documents.create_document(self.row,args)
        self.assertEqual(list(agent.general_tools.workspace(self.row).glob('*.docx')),[])
        result=await agent_documents.create_document(self.row,args)
        acceptance.file_structure(agent.general_tools.workspace(self.row)/result['name'],'发布中断')

    async def test_uncertain_write_error_pauses_before_another_model_call(self):
        store=jobs.TaskStore();store.save(self.row)
        with patch.object(agent,'execute',AsyncMock(side_effect=RuntimeError('after possible write'))):
            await agent.perform(store,self.row,'write_file',{'path':'output.txt','content':'x'})
        saved=store.get(self.row['id'])
        self.assertEqual(saved['status'],'waiting_approval');self.assertTrue(saved['pending']['recovery'])
        self.assertIn('active_operation',saved)
        self.assertEqual(saved['operation_history'][-1]['state'],'failed')

    async def test_legacy_document_uncertainty_is_not_silently_replayed(self):
        self.row['active_operation']={'id':'a'*32,'tool':'create_document','arguments':{'title':'旧任务','content':'旧内容','format':'docx'},'state':'started'}
        store=jobs.TaskStore();store.save(self.row)
        with patch.object(agent.llm_client,'chat',AsyncMock()) as model,patch.object(agent,'execute',AsyncMock()) as execute:
            await agent.run(store,self.row['id'])
        self.assertEqual(store.get(self.row['id'])['status'],'waiting_approval')
        model.assert_not_called();execute.assert_not_called()


class FactGuardTests(unittest.TestCase):
    def test_new_finish_contract_requires_claim_for_every_citation(self):
        for value in ({'source_id':'source','quote':'原文'},{'source_id':'source','quote':'原文','claim':''}):
            with self.assertRaises(ValueError):agent.TOOLS.validate('finish',{'message':'回答','citations':[value]})

    def test_direct_false_quantities_dates_units_and_negation_are_blocked(self):
        cases=[('报销上限为480元。','报销上限为580元。'),('报名截止2026年12月10日18:00。','报名截止2026-12-11 18:00。'),
               ('余额为-480元。','余额为480元。'),
               ('保修期为36个月。','保修期为36天。'),('不允许现金预支。','允许现金预支。'),('支持PDF。','不支持PDF。')]
        for source,claim in cases:self.assertEqual(grounded_facts.contradiction(source,claim)['status'],'blocked',(source,claim))

    def test_equivalent_units_dates_and_metadata_are_not_false_blocked(self):
        cases=[('上限480 CNY。','上限480元。'),('预算1.5万元。','预算15000元。'),('保修36个月。','保修3年。'),
               ('余额为-480元。','余额为-480元。'),('数值1e3。','数值1000。'),
               ('响应1000ms。','响应1秒。'),('截止2026年12月10日18:00。','截止12月10日18:00。'),
               ('上限480元。','上限480元，PDF第3页。'),('截止2026-12-10。','截止2026年。')]
        for source,claim in cases:self.assertNotEqual(grounded_facts.contradiction(source,claim)['status'],'blocked',(source,claim))

    def test_derivation_people_and_conditions_are_explicitly_left_for_review(self):
        cases=[('共2组，每组3人。','计算合计6人。'),('负责人：顾溪。','负责人：林海。'),('参会时长不少于90%。','参会时长90%。')]
        for source,claim in cases:self.assertEqual(grounded_facts.contradiction(source,claim)['status'],'needs_review',(source,claim))

    def test_year_month_aliases_preserve_calendar_values_without_accepting_changed_dates(self):
        equivalents=[('2024年9月入学。','2024-09入学。'),('2024/06本科毕业。','2024年6月本科毕业。'),
                     ('2024-09入学。','2024/9入学。')]
        for source,claim in equivalents:
            self.assertNotEqual(grounded_facts.contradiction(source,claim)['status'],'blocked',(source,claim))
        invalid=[('2024年9月入学。','2024-10入学。'),('2024年入学。','2024-09入学。'),
                 ('2024年9月入学。','2024-09-01入学。'),('2024-09-01入学。','2024-09-02入学。'),
                 ('数值为2024.09。','数值为2024.10。')]
        for source,claim in invalid:
            self.assertEqual(grounded_facts.contradiction(source,claim)['status'],'blocked',(source,claim))

    def test_calendar_spacing_is_not_a_changed_date_and_does_not_join_separate_numbers(self):
        equivalents=[('证书取得于2024年。','证书取得于 2024 年。'),
                     ('CET-6成绩512分，考试时间2023年12月。','CET-6成绩 512 分，考试时间 2023 年 12 月。'),
                     ('截止2026年12月10日18:00。','截止2026 年 12 月 10 日18:00。')]
        for source,claim in equivalents:
            self.assertNotEqual(grounded_facts.contradiction(source,claim)['status'],'blocked',(source,claim))
        for source,claim in [('数值为1 2。','数值为12。'),('2024年取得。','2025 年取得。'),
                             ('截止2026年12月10日。','截止2026 年 12 月 11 日。')]:
            self.assertEqual(grounded_facts.contradiction(source,claim)['status'],'blocked',(source,claim))

    def test_source_repair_feedback_exposes_only_already_read_ids_and_safe_positions(self):
        from backend import ai_quality,document_evidence,tool_validation
        task={'sources':{'known':{'id':'known','text':'已读取的合成材料。'}}}
        with self.assertRaises(document_evidence.EvidenceError) as error:
            ai_quality.finish_check(task,['known','known','sk-private-invalid-value','another-unknown'])
        feedback=tool_validation.validation_feedback(error.exception,'finish')
        self.assertEqual(feedback['available_source_ids'],['known'])
        self.assertEqual(feedback['invalid_source_indexes'],[2,3])
        self.assertNotIn('sk-private-invalid-value',str(feedback))
        with self.assertRaises(document_evidence.EvidenceError) as error:
            document_evidence.build(task,[{'source_id':'unread','quote':'猜测原文','claim':'结论'}],'结论')
        feedback=tool_validation.validation_feedback(error.exception,'finish')
        self.assertEqual(feedback['citation_index'],0)
        self.assertEqual(feedback['available_source_ids'],['known'])

    def test_same_project_conflicts_warn_but_separate_projects_do_not(self):
        source=lambda sid,text:{'source_id':sid,'filename':sid+'.txt','text':text}
        task={'evidence_sources':{'a':source('a','Atlas项目报销上限为480元。'),'b':source('b','Atlas项目报销上限为580元。')}}
        self.assertEqual(len(grounded_facts.conflicts(task)),1)
        task['evidence_sources']['b']=source('b','Other项目报销上限为580元。')
        self.assertEqual(grounded_facts.conflicts(task),[])

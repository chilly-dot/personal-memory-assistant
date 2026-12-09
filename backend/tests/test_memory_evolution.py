"""Dynamic budgets, grounded memory, reviewable merges and graph/account boundaries."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import HTTPException
from pydantic import ValidationError
from backend import conversation_agent as agent, job_agent as jobs, agent_safety
from backend.api import conversation_agent as api, memory as memory_api
from backend.api.settings import AgentSafety
from backend.memory import knowledge as k
from backend.memory.schema import MemoryItem
from backend.memory.semantic import semantic_memory
from backend.runtime_paths import account_scope
from backend.tests.test_conversation_agent import task, decision


class MemoryEvolutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patches=[patch('backend.runtime_paths.ROOT_DATA_DIR',self.root),patch.dict(os.environ,{'PM_SKILLS_DIR':str(self.root/'skills')})]
        for p in self.patches:p.start()
        self.scope=account_scope('knowledge-'+uuid4().hex);self.scope.__enter__()
        self.embed=patch.object(agent.llm_client,'embed',AsyncMock(return_value=(None,0)));self.embed.start()
    def tearDown(self):
        self.embed.stop();self.scope.__exit__(None,None,None)
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()

    def source_task(self,text='我在晨光项目负责数据导入。'):
        row=task();k.add_source(row,'user-1',text,kind='user_message',recorded_at=123456789)
        row['messages']=[{'role':'user','content':text}];return row
    def args(self,quote='我在晨光项目负责数据导入。',**changes):
        return dict(title='晨光项目',topic='晨光项目',category='project',evidence=[{'source_id':'user-1','quote':quote}],confidence=.92,reason='真实项目经历可用于后续简历',entities=['晨光项目'])|changes
    async def item(self,text,title='晨光项目',**meta):
        return await semantic_memory.write(MemoryItem(memory_type='semantic',storage_tier='long',text=text,category='project',metadata={'title':title,**meta}))
    async def propose(self,items,conflict=False):
        response=json.dumps({'groups':[{'item_ids':[it.id for it in items],'title':'晨光项目','reason':'同一项目的互补资料','conflict':conflict}]})
        with patch.object(k.llm_client,'chat',AsyncMock(return_value=response)):
            return await k.propose([it.id for it in items])

    async def test_grounded_save_no_approval_and_same_topic_incremental_merge(self):
        row=self.source_task();one=await k.remember(row,self.args())
        k.add_source(row,'user-2','晨光项目使用 Python。',kind='user_message')
        args=self.args('晨光项目使用 Python。',evidence=[{'source_id':'user-2','quote':'晨光项目使用 Python。'}])
        two=await k.remember(row,args)
        self.assertEqual(one['memory_id'],two['memory_id']);self.assertTrue(two['merged'])
        saved=(await semantic_memory.list_all())[0]
        self.assertIn('负责数据导入',saved.text);self.assertIn('使用 Python',saved.text)
        self.assertEqual(len(saved.metadata['sources']),2);self.assertEqual(len(saved.metadata['history']),1)
        self.assertFalse(agent.TOOLS.needs_approval('remember_fact'));self.assertEqual(agent.TOOLS.get('remember_fact').permission,'memory')
        self.assertTrue((await k.remember(row,args))['deduplicated'])

    async def test_unsupported_quotes_assistant_web_and_fabricated_entities_rejected(self):
        row=self.source_task()
        for kind in ('assistant','webpage','tool'):
            k.add_source(row,'bad','我在晨光项目负责数据导入。',kind=kind)
            with self.assertRaises(ValueError):await k.remember(row,self.args(evidence=[{'source_id':'bad','quote':'我在晨光项目负责数据导入。'}]))
        for args in (self.args(quote='并不存在的引文'),self.args(entities=['编造的人物'])):
            with self.assertRaises(ValueError):await k.remember(row,args)
        self.assertEqual(await semantic_memory.list_all(),[])

    async def test_auto_memory_can_be_disabled(self):
        from backend.config import Config
        with patch.object(Config,'settings',new_callable=lambda:property(lambda _: {'memory':{'auto_semantic':False}})):
            self.assertTrue((await k.remember(self.source_task(),self.args()))['skipped'])
        self.assertEqual(await semantic_memory.list_all(),[])

    async def test_conflicting_new_fact_keeps_both_versions(self):
        row=self.source_task('我的职位是开发工程师。')
        args=self.args('我的职位是开发工程师。',category='info',topic='本人职位',title='职位',entities=[],fact_key='职位')
        old=await k.remember(row,args)
        k.add_source(row,'user-2','我的职位是产品经理。',kind='user_message')
        new=await k.remember(row,args|{'evidence':[{'source_id':'user-2','quote':'我的职位是产品经理。'}]})
        saved=(await semantic_memory.list_all())[0]
        self.assertEqual(old['memory_id'],new['memory_id']);self.assertTrue(new['conflict_pending'])
        self.assertIn('开发工程师',saved.text);self.assertIn('产品经理',saved.text)
        self.assertEqual(saved.metadata['conflicts'][0]['status'],'pending')

    async def test_attachment_registered_only_after_real_read(self):
        from backend.api.attachments import save_upload
        meta=save_upload('project.txt','text/plain','晨光项目使用 Python。'.encode())
        row=task();row['input']['attachments']=[meta];store=jobs.TaskStore();store.save(row)
        await agent.perform(store,row,'read_attachment',{'file_id':meta['file_id'],'offset':0})
        result=row['observations'][-1]['result'];identity=result['memory_source_id']
        saved=await k.remember(row,self.args(evidence=[{'source_id':identity,'quote':'晨光项目使用 Python。'}]))
        self.assertEqual(saved['sources'][0]['kind'],'attachment');self.assertEqual(saved['sources'][0]['file_id'],meta['file_id'])

    async def test_model_selects_automatic_memory_then_finishes(self):
        row=self.source_task();store=jobs.TaskStore();store.save(row)
        with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=[decision('remember_fact',self.args()),decision('finish',message='已记住项目经历')])):
            await agent.run(store,row['id'])
        saved=store.get(row['id']);self.assertEqual(saved['status'],'completed');self.assertIsNone(saved['pending'])
        self.assertEqual(saved['observations'][0]['tool'],'remember_fact');self.assertEqual(len(await semantic_memory.list_all()),1)

    async def test_model_self_stops_before_budget(self):
        row=task();store=jobs.TaskStore();store.save(row)
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('finish',message='完成'))):await agent.run(store,row['id'])
        row=store.get(row['id']);self.assertEqual(row['safety']['steps'],1);self.assertEqual(row['status'],'completed')

    async def test_step_budget_pauses_and_explicit_continue_resets(self):
        row=task();row['safety']={'max_steps':14,'timeout_seconds':60,'steps':0,'elapsed_seconds':0};store=jobs.TaskStore();store.save(row)
        with patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('list_todos'))) as model:await agent.run(store,row['id'])
        row=store.get(row['id']);self.assertEqual(model.await_count,14);self.assertEqual(row['status'],'paused');self.assertEqual(row['safety_exhausted'],'steps');self.assertEqual(len(row['observations']),14)
        with patch.object(api,'launch') as launch:
            await api.continue_task(row['id'],api.ContinueInput(answer=''))
        continued=launch.call_args.args[1]
        self.assertEqual(continued['safety']['steps'],0);self.assertNotIn('safety_exhausted',continued)
        self.assertEqual(len(continued['observations']),14)

    async def test_total_timeout_cancels_and_saves_checkpoint(self):
        row=task();row['safety']={'max_steps':100,'timeout_seconds':.05,'steps':0,'elapsed_seconds':0};store=jobs.TaskStore();store.save(row)
        async def slow(*args,**kwargs):await asyncio.sleep(2);return decision('finish',message='too late')
        with patch.object(agent.llm_client,'chat',side_effect=slow):await agent.run(store,row['id'])
        row=store.get(row['id']);self.assertEqual(row['status'],'paused');self.assertEqual(row['safety_exhausted'],'timeout');self.assertGreater(row['safety']['elapsed_seconds'],.04)
        self.assertEqual(row['reply'],'')

    async def test_approval_retains_budget_without_counting_human_wait(self):
        row=task();store=jobs.TaskStore();store.save(row)
        clock=SimpleNamespace(monotonic=Mock(side_effect=[100,100.02,3700,3700.03]))
        with patch.object(agent,'time',clock), patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('create_todo',{'title':'待核对'}))):await agent.run(store,row['id'])
        row=store.get(row['id']);self.assertEqual(row['safety']['steps'],1);self.assertEqual(row['status'],'waiting_approval');spent=row['safety']['elapsed_seconds']
        pending=row['pending'];row['status']='running';store.save(row)
        with patch.object(agent,'time',clock), patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('finish',message='完成'))):await agent.run(store,row['id'],pending)
        final=store.get(row['id']);self.assertEqual(final['safety']['steps'],2)
        self.assertAlmostEqual(spent,.02);self.assertAlmostEqual(final['safety']['elapsed_seconds'],.05)

    async def test_preview_is_read_only_then_merge_preserves_aliases_and_history(self):
        one=await self.item('晨光项目负责导入。',confidence=.9,tags=['a']);two=await self.item('晨光项目使用 Python。',confidence=.8)
        plan=await self.propose([one,two]);self.assertEqual(len(await semantic_memory.list_all()),2)
        merged=await k.apply_plan(plan['id'],['0']);self.assertEqual(len(merged['merged']),1)
        items=await semantic_memory.list_all();self.assertEqual(len(items),1);saved=items[0]
        self.assertIn(one.text,saved.text);self.assertIn(two.text,saved.text);self.assertEqual(len(saved.metadata['history']),2);self.assertEqual(len(saved.metadata['sources']),2)
        self.assertEqual(saved.metadata['confidence'],.8);self.assertEqual(semantic_memory.resolve_id(two.id),one.id)
        self.assertEqual(len(await semantic_memory.list_all(include_archived=True)),2)
        self.assertEqual((await k.apply_plan(plan['id'],['0']))['merged'],[])
        search=await semantic_memory.read('Python',10);self.assertEqual([it.id for it in search],[one.id])

    async def test_merged_conflicts_survive_and_user_can_resolve_without_erasing_text(self):
        one=await self.item('原职位：工程师。');two=await self.item('现职位：经理。',conflicts=[{'status':'pending','reason':'历史冲突'}])
        plan=await self.propose([one,two],True);await k.apply_plan(plan['id'],['0'])
        result=await memory_api.update_entry(one.id,memory_api.EntryPatch(resolve_conflicts=True,confidence=.7))
        self.assertEqual(len(result['metadata']['conflicts']),2);self.assertTrue(all(c['status']=='resolved' for c in result['metadata']['conflicts']))
        self.assertIn('工程师',result['text']);self.assertIn('经理',result['text'])

    async def test_stale_plan_rejected_without_partial_merge(self):
        one=await self.item('原文一');two=await self.item('原文二');plan=await self.propose([one,two])
        await semantic_memory.update(two.id,{'text':'用户更新后的原文'})
        with self.assertRaisesRegex(ValueError,'变化'):await k.apply_plan(plan['id'],['0'])
        self.assertEqual(len(await semantic_memory.list_all()),2)

    async def test_plan_and_graph_are_account_scoped(self):
        one=await self.item('晨光事实一',topic='晨光');two=await self.item('晨光事实二',topic='晨光');plan=await self.propose([one,two])
        with account_scope('other-'+uuid4().hex):
            with self.assertRaises(ValueError):await k.apply_plan(plan['id'],['0'])
            self.assertEqual(k.graph(await semantic_memory.list_all())['nodes'],[])

    async def test_model_cannot_merge_unknown_or_repeated_ids(self):
        one=await self.item('事实一');two=await self.item('事实二')
        for ids in ([one.id,one.id],[one.id,'invented']):
            raw=json.dumps({'groups':[{'item_ids':ids,'title':'test','reason':'test'}]})
            with patch.object(k.llm_client,'chat',AsyncMock(return_value=raw)):
                with self.assertRaises(ValueError):await k.propose([one.id,two.id])
        self.assertEqual(len(await semantic_memory.list_all()),2)

    async def test_graph_focused_links_and_unknown_focus(self):
        one=await self.item('晨光事实一',topic='晨光',entities=['晨光']);two=await self.item('晨光事实二',topic='晨光');await self.item('其他项目',title='其他')
        from backend.memory.schema import Attachment
        shared=Attachment(file_id='shared-file',filename='共同资料.txt',path='attachments/shared.txt')
        one.attachments=[shared];two.attachments=[shared]
        graph=k.graph(await semantic_memory.list_all(),one.id,limit=1)
        self.assertEqual(graph['visible_memories'],1);self.assertTrue(any(n['id']==one.id for n in graph['nodes']));self.assertTrue(graph['truncated'])
        graph=k.graph(await semantic_memory.list_all(),one.id)
        memories={n['id'] for n in graph['nodes'] if n['kind']=='memory'};self.assertEqual(memories,{one.id,two.id})
        file_hub=next(n for n in graph['nodes'] if n['kind']=='source' and n['label']=='共同资料.txt')
        self.assertEqual(len([e for e in graph['edges'] if e['target']==file_hub['id']]),2)
        with self.assertRaises(ValueError):k.graph(await semantic_memory.list_all(),'invented')

    async def test_provenance_edit_preserves_history_and_validates(self):
        one=await self.item('真实原文',confidence=.9)
        source={'source_id':'manual-proof','quote':'人工核对引用','kind':'manual','confidence':.8,'recorded_at':1000}
        result=await memory_api.update_entry(one.id,memory_api.EntryPatch(sources=[source],confidence=None))
        self.assertIsNone(result['metadata']['confidence']);self.assertEqual(result['metadata']['sources'][0]['quote'],source['quote']);self.assertEqual(result['metadata']['history'][0]['text'],'真实原文')
        with self.assertRaises(ValidationError):memory_api.EntryPatch(confidence=1.1)
        with self.assertRaises(HTTPException):await memory_api.update_entry(one.id,memory_api.EntryPatch(sources=[{'quote':'missing ID'}]))
        with self.assertRaises(HTTPException) as stale:
            await memory_api.update_entry(one.id,memory_api.EntryPatch(confidence=.1,expected_updated_at=one.updated_at-1))
        self.assertEqual(stale.exception.status_code,409)

    def test_safety_settings_validate_bounds(self):
        for values in ({'max_steps':0},{'max_steps':5001},{'timeout_seconds':0},{'timeout_seconds':86401}):
            with self.assertRaises(ValidationError):AgentSafety(**values)

    async def test_legacy_consolidation_uses_user_quotes_not_assistant_or_summary(self):
        from backend.memory.summarizer import Summarizer
        user=MemoryItem(memory_type='working',storage_tier='short',text='我在晨光项目负责数据导入。',metadata={'role':'user'})
        assistant=MemoryItem(memory_type='working',storage_tier='short',text='你主导了国家项目。',metadata={'role':'assistant'})
        args=self.args(evidence=[{'source_id':user.id,'quote':user.text}])
        with patch.object(k.llm_client,'chat',AsyncMock(return_value=json.dumps([args],ensure_ascii=False))) as model:
            stats=await Summarizer()._extract_memories([user,assistant])
        self.assertEqual(stats['archive'],1);payload=json.loads(model.call_args.args[0][1]['content'])
        self.assertEqual(len(payload),1);self.assertEqual(payload[0]['source_id'],user.id)
        saved=(await semantic_memory.list_all())[0];self.assertEqual(saved.text,user.text)

    async def test_conflict_keys_do_not_cross_unrelated_people(self):
        row=self.source_task('张明的职位是工程师。')
        await k.remember(row,self.args('张明的职位是工程师。',topic='张明',title='张明',entities=['张明'],category='info',fact_key='职位'))
        k.add_source(row,'user-2','李华的职位是经理。',kind='user_message')
        result=await k.remember(row,self.args(topic='李华',title='李华',entities=['李华'],category='info',fact_key='职位',evidence=[{'source_id':'user-2','quote':'李华的职位是经理。'}]))
        self.assertFalse(result['conflict_pending']);self.assertEqual(len(await semantic_memory.list_all()),2)

    async def test_cancelled_update_does_not_leave_unpersisted_memory_changes(self):
        one=await self.item('应保留的旧原文');started=asyncio.Event()
        async def delayed(*args,**kwargs):started.set();await asyncio.sleep(30);return (None,0)
        with patch.object(k.llm_client,'embed',side_effect=delayed):
            runner=asyncio.create_task(semantic_memory.update(one.id,{'text':'尚未提交的新内容'}))
            await started.wait();runner.cancel()
            with self.assertRaises(asyncio.CancelledError):await runner
        self.assertEqual((await semantic_memory.list_all())[0].text,'应保留的旧原文')

    async def test_confirmed_merged_topic_accepts_later_grounded_facts(self):
        one=await self.item('晨光事实一');two=await self.item('晨光事实二');plan=await self.propose([one,two]);await k.apply_plan(plan['id'],['0'])
        result=await k.remember(self.source_task(),self.args());self.assertEqual(result['memory_id'],one.id);self.assertTrue(result['merged'])
        self.assertEqual(len(await semantic_memory.list_all()),1)

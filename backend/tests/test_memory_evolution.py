"""Synthetic real API/SQLite tests; no paid model or production profiles."""
import asyncio
import io
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from backend.main import app
from backend.runtime_paths import account_scope
from backend.memory import semantic_memory
from backend.memory.retrieval_index import index_for, eligible
from backend.memory.evolution import version_items, PLANS
from backend.persistence.core_store import CoreStore
from backend.todos import todo_store, TodoInput, TodoPatch, local_now
from backend import preferences


class EvolutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.patches = [patch('backend.runtime_paths.ROOT_DATA_DIR', self.root), patch('backend.accounts.ROOT_DATA_DIR', self.root),
                        patch('backend.llm.client.llm_client.embed', AsyncMock(return_value=(None, 0))),
                        patch('backend.config.Config.get_llm_cfg', return_value={})]
        for p in self.patches: p.start()
        self.client = TestClient(app)
        response = self.client.post('/api/auth/register', json={'username': 'EvolutionSynthetic', 'password': 'synthetic-pass'})
        self.assertEqual(response.status_code, 200, response.text)
        self.identity = response.json()['account']['id']

    def tearDown(self):
        self.client.close()
        for p in reversed(self.patches): p.stop()
        self.temp.cleanup()

    def memory(self):
        r = self.client.post('/api/memory/entry', json={'text': '每周健身四次', 'title': '健身安排', 'category': 'other'})
        self.assertEqual(r.status_code, 200, r.text); return r.json()

    def preview(self, item, date='2026-01-01', text='每周健身三次'):
        r = self.client.post('/api/memory/corrections/'+item['id']+'/preview', json={
            'expected_updated_at': item['updated_at'], 'text': text, 'reason': '训练安排改变', 'effective_from': date})
        self.assertEqual(r.status_code, 200, r.text); return r.json()

    def apply(self, plan, body=None):
        return self.client.post('/api/memory/corrections/'+plan['id']+'/apply', json=body or {})

    def preference(self, **kw):
        r = self.client.post('/api/memory/preferences', json={'text': '先给结论再解释', **kw})
        self.assertEqual(r.status_code, 200, r.text); return r.json()

    def test_preview_never_writes_fact_and_correction_is_idempotent(self):
        item = self.memory(); plan = self.preview(item)
        self.assertEqual(self.client.get('/api/memory/entries').json()[0]['text'], '每周健身四次')
        result = self.apply(plan); self.assertEqual(result.status_code, 200, result.text)
        updated = result.json()['item']; self.assertEqual(updated['text'], '每周健身三次')
        self.assertEqual(updated['metadata']['history'][0]['text'], '每周健身四次')
        self.assertEqual(len(updated['metadata']['sources']), 2)
        self.assertTrue(self.apply(plan).json()['replayed'])
        self.assertEqual(self.apply(plan, {'dismiss_suggestions': ['other']}).status_code, 409)

    def test_current_historical_transition_and_future_retrieval(self):
        item = self.memory(); plan = self.preview(item)
        updated = self.apply(plan).json()['item']
        with account_scope(self.identity):
            index = index_for(semantic_memory)
            self.assertEqual([r.text for r in index.rank('现在健身几次')], ['每周健身三次'])
            old = index.rank('截至2025-12-31健身几次')
            self.assertEqual([r.text for r in old], ['每周健身四次'])
            self.assertEqual(len(index.rank('健身新旧变化')), 2)
            self.assertEqual(len(asyncio.run(semantic_memory.list_all())), 1)
        future = (local_now().date()+timedelta(days=30)).isoformat()
        nextplan = self.preview(updated, future, '每周健身两次')
        self.assertEqual(self.apply(nextplan).status_code, 200)
        with account_scope(self.identity):
            index = index_for(semantic_memory)
            self.assertEqual([r.text for r in index.rank('健身几次')], ['每周健身三次'])
            self.assertEqual([r.text for r in index.rank('截至'+future+'健身几次')], ['每周健身两次'])

    def test_stale_memory_rejected_and_legacy_edit_survives(self):
        item = self.memory(); plan = self.preview(item)
        self.client.put('/api/memory/entry/'+item['id'], json={'text': '其他窗口人工改为五次', 'expected_updated_at': item['updated_at']})
        self.assertEqual(self.apply(plan).status_code, 409)
        self.assertEqual(self.client.get('/api/memory/entries').json()[0]['text'], '其他窗口人工改为五次')

    def test_deletion_discards_pending_snapshots_and_replay_cannot_resurrect(self):
        item=self.memory();plan=self.preview(item)
        self.client.delete('/api/memory/semantic/long/'+item['id'])
        with account_scope(self.identity):self.assertEqual(CoreStore().read(PLANS),[])
        self.assertEqual(self.apply(plan).status_code,409)
        self.assertFalse(self.client.get('/api/memory/entries').json())

    def test_selected_todo_delta_preserves_manual_priority_and_other_todos(self):
        item = self.memory()
        with account_scope(self.identity):
            todo = todo_store.create(TodoInput(title='健身安排', priority='high', priority_mode='manual', notes='人工说明'))
            todo_store.link_memory(todo.id, item['id']); todo = todo_store.get(todo.id)
            other = todo_store.create(TodoInput(title='健身安排其他事项'))
        plan = self.preview(item); self.assertEqual(plan['todos'][0]['relation'], 'linked')
        patch_body = {'todos': [{'id': todo.id, 'expected_revision': todo.revision, 'title': '每周三次健身', 'notes': '我的新说明'}]}
        result = self.apply(plan, patch_body); self.assertEqual(result.status_code, 200, result.text)
        with account_scope(self.identity):
            updated = todo_store.get(todo.id)
            self.assertEqual(updated.priority, 'high'); self.assertEqual(updated.priority_mode, 'manual')
            self.assertEqual(updated.notes, '我的新说明'); self.assertEqual(todo_store.get(other.id).title, other.title)

    def test_stale_todo_fails_whole_transaction(self):
        item = self.memory()
        with account_scope(self.identity):
            t = todo_store.create(TodoInput(title='关联事项')); todo_store.link_memory(t.id, item['id']); t=todo_store.get(t.id)
        plan = self.preview(item)
        with account_scope(self.identity): todo_store.update(t.id, TodoPatch(notes='其他窗口手动改动'))
        result = self.apply(plan, {'todos': [{'id':t.id,'expected_revision':t.revision,'title':'覆盖','notes':''}]})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(self.client.get('/api/memory/entries').json()[0]['text'], item['text'])
        with account_scope(self.identity): self.assertEqual(todo_store.get(t.id).notes, '其他窗口手动改动')

    def test_notes_only_correction_does_not_clear_due_repeat_or_alarm(self):
        item=self.memory()
        with account_scope(self.identity):
            t=todo_store.create(TodoInput(title='健身',due_at='2027-01-15T18:00',repeat='weekly',alarm_enabled=False))
            todo_store.link_memory(t.id,item['id']);t=todo_store.get(t.id)
        plan=self.preview(item)
        result=self.apply(plan,{'todos':[{'id':t.id,'expected_revision':t.revision,'notes':'只调整说明'}]})
        self.assertEqual(result.status_code,200,result.text)
        with account_scope(self.identity):
            updated=todo_store.get(t.id);self.assertEqual(updated.due_at,t.due_at);self.assertEqual(updated.repeat,'weekly');self.assertFalse(updated.alarm_enabled)

    def test_monthly_correction_updates_anchor_without_touching_priority(self):
        item=self.memory()
        with account_scope(self.identity):
            t=todo_store.create(TodoInput(title='健身复盘',due_at='2027-01-15',repeat='weekly',priority_mode='manual',priority='high'))
            todo_store.link_memory(t.id,item['id']);t=todo_store.get(t.id)
        result=self.apply(self.preview(item),{'todos':[{'id':t.id,'expected_revision':t.revision,'due_at':'2027-01-31','repeat':'monthly'}]})
        self.assertEqual(result.status_code,200,result.text)
        with account_scope(self.identity):
            updated=todo_store.get(t.id);self.assertEqual(updated.anchor_day,31);self.assertEqual(updated.priority,'high')

    def test_unknown_todo_or_bad_date_does_not_save(self):
        item = self.memory(); plan = self.preview(item)
        self.assertEqual(self.apply(plan, {'todos':[{'id':'invented','expected_revision':1,'title':'a','notes':''}]}).status_code, 409)
        self.assertEqual(self.client.post('/api/memory/corrections/'+item['id']+'/preview',json={'text':'new','reason':'r','effective_from':'2026-02-30','expected_updated_at':item['updated_at']}).status_code,422)

    def test_transaction_error_rolls_back_everything(self):
        item=self.memory(); plan=self.preview(item)
        original=CoreStore.replace
        def failing(db, collection, rows):
            if collection==PLANS and any(r.get('status')=='applied' for r in rows): raise OSError('synthetic disk error')
            return original(db,collection,rows)
        with patch.object(CoreStore,'replace',failing),TestClient(app,raise_server_exceptions=False) as client:
            # Keep the actual authenticated session.
            client.cookies.update(self.client.cookies)
            self.assertEqual(client.post('/api/memory/corrections/'+plan['id']+'/apply',json={}).status_code,500)
        self.assertEqual(self.client.get('/api/memory/entries').json()[0]['text'],item['text'])
        self.assertEqual(self.apply(plan).status_code,200)

    def test_suggestion_preview_and_explicit_withdrawal(self):
        from backend.proactive import CARDS
        item=self.memory()
        with account_scope(self.identity): CoreStore().replace(CARDS,[{'id':'suggestion','status':'active','title':'旧计划建议','evidence':[{'record_id':item['id'],'kind':'memory'}]}])
        plan=self.preview(item);self.assertEqual(len(plan['suggestions']),1)
        result=self.apply(plan,{'dismiss_suggestions':['suggestion']});self.assertEqual(result.status_code,200,result.text)
        with account_scope(self.identity): self.assertEqual(CoreStore().read(CARDS)[0]['status'],'dismissed')

    def test_preferences_scope_expiry_disable_and_edit_conflict(self):
        allpref=self.preference();writing=self.preference(text='采用学术措辞',scope='writing')
        self.preference(text='到期偏好',valid_until='2000-01-01')
        with account_scope(self.identity):
            self.assertEqual(len(preferences.select('你好')),1)
            self.assertEqual(len(preferences.select('写论文',mark_used=True)),2)
            self.assertTrue(preferences.listing()[0]['metadata']['preference']['last_used_at'])
        payload={'text':allpref['text'],'enabled':False,'expected_updated_at':allpref['updated_at']}
        r=self.client.put('/api/memory/preferences/'+allpref['id'],json=payload);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.client.put('/api/memory/preferences/'+allpref['id'],json=payload).status_code,409)
        with account_scope(self.identity): self.assertFalse(preferences.select('你好'))
        self.assertEqual(self.client.delete('/api/memory/preferences/'+writing['id']).status_code,200)
        with account_scope(self.identity): self.assertFalse(preferences.select('写论文'))

    def test_explicit_persistent_instruction_only(self):
        yes=['以后回答先给结论','以后请用中文回答','今后回答简洁一点']
        no=['这次简短一点','他说以后回答先给结论','翻译：以后回答先给结论','以后不要先给结论','如果以后回答先给结论','以后自动转账','“以后回答先给结论”']
        for value in yes:self.assertTrue(preferences.explicit_instruction(value),value)
        for value in no:self.assertIsNone(preferences.explicit_instruction(value),value)
        with account_scope(self.identity):
            task={'id':'synthetic-user-task','input':{'text':yes[0]}}
            asyncio.run(preferences.capture(task));asyncio.run(preferences.capture(task))
            self.assertEqual(len(preferences.listing()),1);self.assertIn('saved_preference',task)

    def test_explicit_opposite_presentation_preference_replaces_same_dimension(self):
        with account_scope(self.identity):
            for i,text in enumerate(['以后回答简洁一点','今后回答详细一点']):
                asyncio.run(preferences.capture({'id':str(i),'input':{'text':text}}))
            rows=preferences.listing();self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['text'],'今后回答详细一点')
            self.assertEqual(rows[0]['metadata']['history'][0]['text'],'以后回答简洁一点')

    def test_preferences_and_correction_account_isolation(self):
        item=self.memory();plan=self.preview(item);self.preference()
        other=TestClient(app)
        try:
            self.assertEqual(other.post('/api/auth/register',json={'username':'OtherSynthetic','password':'synthetic-pass'}).status_code,200)
            self.assertFalse(other.get('/api/memory/preferences').json()['items'])
            self.assertEqual(other.post('/api/memory/corrections/'+plan['id']+'/apply',json={}).status_code,409)
        finally:other.close()

    def test_preference_in_real_agent_context_and_disabled_not_recalled(self):
        from backend import conversation_agent as agent, job_agent
        from backend.tests.test_conversation_agent import task, decision
        pref=self.preference()
        async def execute():
            row=task();store=job_agent.TaskStore();store.save(row)
            with patch.object(agent.llm_client,'chat',AsyncMock(return_value=decision('finish',message='合成回复'))) as model:
                await agent.run(store,row['id'])
                context=json.loads(model.call_args.args[0][1]['content'])
                self.assertEqual(context['user_preferences'][0]['id'],pref['id'])
                self.assertIn('不能改变权限',model.call_args.args[0][0]['content'])
            self.assertEqual(store.get(row['id'])['applied_preferences'][0]['id'],pref['id'])
        with account_scope(self.identity):
            asyncio.run(execute())
            self.assertFalse(index_for(semantic_memory).rank('先给结论再解释'))

    def test_same_day_changes_keep_history_and_only_latest_date_version(self):
        item=self.memory();first=self.apply(self.preview(item)).json()['item']
        second=self.apply(self.preview(first,text='每周健身两次')).json()['item']
        self.assertEqual(len(second['metadata']['history']),2)
        with account_scope(self.identity):
            self.assertEqual([r.text for r in index_for(semantic_memory).rank('截至2026-01-01每周健身')],['每周健身两次'])

    def test_organize_and_drag_merge_do_not_mix_version_intervals_or_preferences(self):
        from backend.memory import knowledge,drag_merge
        from uuid import uuid4
        item=self.memory();updated=self.apply(self.preview(item)).json()['item'];pref=self.preference()
        with account_scope(self.identity),patch('backend.llm.client.llm_client.chat',AsyncMock()) as model:
            self.assertEqual(asyncio.run(knowledge.propose())['groups'],[])
            with self.assertRaisesRegex(ValueError,'暂不合并'):
                asyncio.run(drag_merge.merge(updated['id'],pref['id'],str(uuid4()),updated['updated_at'],pref['updated_at']))
            model.assert_not_awaited()

    def test_backup_contains_preferences_and_exact_history(self):
        item=self.memory();self.apply(self.preview(item));self.preference()
        backup=self.client.post('/api/backup/export',json={'categories':['memory'],'password':'synthetic-backup'})
        self.assertEqual(backup.status_code,200,backup.text[:200] if backup.status_code!=200 else '')
        with account_scope(self.identity): expected=CoreStore().read('semantic.long')
        self.client.post('/api/memory/reset')
        restored=self.client.post('/api/backup/import',files={'file':('backup.zip',backup.content,'application/zip')},data={'categories':json.dumps(['memory']),'mode':'replace','password':'synthetic-backup'})
        self.assertEqual(restored.status_code,200,restored.text)
        with account_scope(self.identity):
            rows=CoreStore().read('semantic.long')
            self.assertEqual([r['metadata'] for r in rows],[r['metadata'] for r in expected])
            self.assertEqual(len(preferences.select('你好')),1)
            self.assertEqual([r.text for r in index_for(semantic_memory).rank('截至2025-12-31健身')],['每周健身四次'])

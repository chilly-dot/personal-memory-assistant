import asyncio
from unittest.mock import AsyncMock, patch
import unittest
from backend import conversation_agent as agent, job_agent as jobs
from backend.tests import test_conversation_agent as fixtures
from backend.tests.test_conversation_agent import task, decision

class SimulatedCrash(BaseException): pass

class TaskRecoveryTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.ExecutionTests.setUp
    tearDown = fixtures.ExecutionTests.tearDown

    async def crashed_tool(self, tool, args):
        row=task(); store=jobs.TaskStore(); store.save(row)
        execute=agent.execute
        async def execute_then_crash(*args):
            await execute(*args)
            raise SimulatedCrash()
        with patch.object(agent, 'execute', execute_then_crash):
            with self.assertRaises(SimulatedCrash): await agent.perform(store, row, tool, args)
        saved=store.get(row['id'])
        self.assertEqual(saved['active_operation']['state'], 'started')
        with patch.object(agent.llm_client, 'chat', AsyncMock(return_value=decision('finish', message='恢复完成'))):
            await agent.run(store, row['id'])
        self.assertNotIn('active_operation', store.get(row['id']))
        return store.get(row['id'])

    async def test_todo_committed_before_crash_is_not_duplicated(self):
        row=await self.crashed_tool('create_todo', {'title':'故障测试待办'})
        self.assertEqual(len(agent.todo_store.list('all')), 1)
        self.assertEqual(row['status'], 'completed')

    async def test_memory_committed_before_crash_is_not_duplicated_or_reembedded(self):
        with patch.object(agent.llm_client, 'embed', AsyncMock(return_value=([],0))) as embed:
            await self.crashed_tool('write_memory', {'title':'合成恢复记忆','text':'用户明确给出的合成事实','category':'other'})
        self.assertEqual(len(await agent.semantic_memory.list_all()), 1)
        self.assertEqual(embed.await_count, 1)

    async def test_uncertain_external_write_pauses_before_planning_or_reexecution(self):
        row=task(); row['active_operation']={'id':'a'*32,'state':'started','tool':'run_python','arguments':{'code':'print(1)'}}
        store=jobs.TaskStore();store.save(row)
        with patch.object(agent,'execute',AsyncMock()) as execute, patch.object(agent.llm_client,'chat',AsyncMock()) as model:
            await agent.run(store,row['id'])
        saved=store.get(row['id'])
        self.assertEqual(saved['status'],'waiting_approval')
        self.assertTrue(saved['pending']['recovery'])
        execute.assert_not_called();model.assert_not_called()

    async def test_cancel_preserves_started_intent_for_recovery(self):
        row=task();store=jobs.TaskStore();store.save(row)
        with patch.object(agent,'execute',AsyncMock(side_effect=asyncio.CancelledError)):
            with self.assertRaises(asyncio.CancelledError): await agent.perform(store,row,'list_todos',{})
        self.assertEqual(store.get(row['id'])['active_operation']['tool'],'list_todos')

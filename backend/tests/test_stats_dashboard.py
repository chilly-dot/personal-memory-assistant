"""Statistics aggregation contracts, isolated from account files and models."""
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch

from backend.api import memory as api
from backend.memory.schema import MemoryItem, Attachment
from backend.todos import TodoItem


class StatisticsTests(unittest.IsolatedAsyncioTestCase):
    async def read_stats(self, memories=(), episodes=(), working=(), todos=()):
        with patch.object(api,'semantic_memory') as semantic, \
             patch.object(api,'episodic_memory') as episodic, \
             patch.object(api,'working_memory') as short, \
             patch.object(api, 'todo_store') as store:
            semantic.list_all=AsyncMock(return_value=list(memories))
            episodic.list_all=AsyncMock(return_value=list(episodes))
            short.list_all=AsyncMock(return_value=list(working))
            store.list.return_value=list(todos)
            return await api.memory_stats_full()

    async def test_empty_account_has_no_fabricated_growth_categories_or_visits(self):
        result=await self.read_stats()
        self.assertEqual(result['totals'], {'semantic':0,'episodic':0,'working':0,'attachments':0})
        self.assertEqual(result['growth'], [])
        self.assertEqual(result['by_category'], {})
        self.assertEqual(result['top_accessed'], [])
        self.assertEqual(result['todos']['total'], 0)

    async def test_aggregation_matches_records_and_refresh_does_not_increment_access(self):
        rows=[]
        for index,(day,category,access) in enumerate([('2026-12-01','info',4),('2026-11-01','project',9),('2026-12-05',None,0),('2026-12-01','info',0)]):
            rows.append(MemoryItem(memory_type='semantic',storage_tier='long',text=f'记录 {index}',category=category,
                created_at=int(datetime.fromisoformat(day+'T12:00:00').timestamp()*1000),access_count=access,
                metadata={'title':f'标题 {index}'},attachments=[Attachment(file_id=f'file-{index}',filename='合成.txt',path=f'attachments/{index}.txt')] if index<2 else []))
        todos=[TodoItem(title='过期待办',status='pending',due_at='2001-01-01',alarm_enabled=False),TodoItem(title='完成待办',status='completed',alarm_enabled=False)]
        result=await self.read_stats(rows,[object(),object()],[object()],todos)
        self.assertEqual(result['totals'], {'semantic':4,'episodic':2,'working':1,'attachments':2})
        self.assertEqual(result['by_category'], {'info':2,'project':1,'other':1})
        self.assertEqual(result['growth'], [{'date':'2026-11-01','count':1},{'date':'2026-12-01','count':3},{'date':'2026-12-05','count':4}])
        self.assertEqual(result['top_accessed'][0]['title'], '标题 1')
        self.assertEqual(result['todos'], {'total':2,'pending':1,'completed':1,'overdue':1})
        self.assertEqual([row.access_count for row in rows], [4,9,0,0])

    async def test_unavailable_todo_storage_does_not_report_a_false_zero(self):
        with patch.object(api,'semantic_memory') as semantic, \
             patch.object(api,'episodic_memory') as episodic, \
             patch.object(api,'working_memory') as short, \
             patch.object(api,'todo_store') as store:
            semantic.list_all=AsyncMock(return_value=[])
            episodic.list_all=AsyncMock(return_value=[])
            short.list_all=AsyncMock(return_value=[])
            store.list.side_effect=OSError('storage unavailable')
            with self.assertRaises(OSError):
                await api.memory_stats_full()

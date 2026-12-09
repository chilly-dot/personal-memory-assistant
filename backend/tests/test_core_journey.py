"""Import -> memory retrieval -> linked todo -> account switch with real HTTP handlers/storage."""
import json
import unittest
from unittest.mock import AsyncMock, patch

from backend.llm.client import llm_client
from backend.tests import test_accounts as fixtures


class CoreJourneyTests(unittest.TestCase):
    setUp = fixtures.AccountTests.setUp
    tearDown = fixtures.AccountTests.tearDown
    register = fixtures.AccountTests.register
    login = fixtures.AccountTests.login

    def test_file_to_searchable_memory_and_todo_survives_account_switch(self):
        self.register()
        source = '合成资料：星帆项目使用FastAPI与SQLite。报名截止2026年12月10日18:00。'
        with patch.object(llm_client, 'chat', AsyncMock(return_value=json.dumps({
                'title': '星帆项目', 'category': 'project', 'text': source, 'tags': ['合成'],
                'event_time': '2026-12-10'}, ensure_ascii=False))), patch.object(
                llm_client, 'embed', AsyncMock(return_value=(None, 0))):
            response = self.client.post('/api/import/files', files={'files': ('星帆资料.txt', source.encode())})
            self.assertEqual(response.status_code, 200, response.text)
            draft = response.json()['drafts'][0]
            saved = self.client.post('/api/import/commit', json={'items': [draft]})
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json()['saved'], 1)
            found = self.client.post('/api/memory/search', json={'query': '星帆', 'top_k': 5})
            self.assertEqual(found.status_code, 200, found.text)
            self.assertIn('星帆', found.text)
        attachment = draft['attachments'][0]
        todo = self.client.post('/api/todos', json={
            'title': '提交星帆项目报名', 'due_at': '2026-12-10T18:00', 'attachments': [attachment]})
        self.assertEqual(todo.status_code, 201, todo.text)
        identity = todo.json()['id']
        url = '/api/attachments/' + attachment['file_id']
        self.assertEqual(self.client.get(url).content, source.encode())
        self.register('Bob', 'bob-password')
        self.assertEqual(self.client.get('/api/memory/entries').json(), [])
        self.assertEqual(self.client.get('/api/todos').json(), [])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.login()
        rows = self.client.get('/api/todos').json()
        self.assertEqual(rows[0]['id'], identity)
        self.assertEqual(rows[0]['due_at'], '2026-12-10T18:00')
        self.assertEqual(self.client.get(url).content, source.encode())
        self.assertEqual(len(self.client.get('/api/memory/entries').json()), 1)

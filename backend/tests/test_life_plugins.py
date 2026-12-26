"""Round two. Isolated accounts, real permission gates, no model/network calls."""
import asyncio
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from backend import plugins
from backend.runtime_paths import account_scope
from backend.tests import test_mobile_workspace as fixture
from backend.todos import LOCAL_TZ, local_now


class LifePlugins(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown, self)
        with account_scope(self.account):
            rows = {}
            for pid in ('habits', 'agenda', 'weekly', 'ledger', 'diet'):
                root = plugins.package_root(pid)
                root.mkdir(parents=True, exist_ok=True)
                (root/'view.html').write_text('<section></section>', encoding='utf-8')
                rows[pid] = dict(enabled=False, sha256=plugins.CATALOG[pid]['sha256'])
            plugins.save(rows)
        self.today = str(local_now().date())

    def enable(self, pid, *sources, agent=False, status=200):
        response = self.pc.put('/api/plugins/'+pid, json=dict(enabled=True, permissions=plugins.OFFICIAL[pid][2],
                                                               agent=agent, sources=sources))
        self.assertEqual(response.status_code, status, response.text)

    def create(self, weekdays=None):
        self.enable('habits')
        data = dict(name='合成阅读', time='19:05', weekdays=weekdays or list(range(7)))
        response = self.pc.post('/api/habits', json=data)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_check_in_streak_and_archive(self):
        start = datetime(2026, 12, 18, 10, tzinfo=LOCAL_TZ)
        with patch('backend.api.habits.local_now', return_value=start) as clock:
            row = self.create([0, 4])
            path = '/api/habits/'+row['id']
            def mark(offset, revision, done=True):
                return self.pc.put(path+'/mark', json=dict(day=str((start+timedelta(days=offset)).date()),
                                                            done=done, revision=revision)).status_code
            self.assertEqual(mark(3, 1), 422)
            self.assertEqual(mark(0, 1), 200)
            self.assertEqual(mark(0, 1), 409)
            clock.return_value = start + timedelta(days=3)
            self.assertEqual(mark(1, 2), 422)
            self.assertEqual(mark(3, 2), 200)
            self.assertEqual(self.pc.get('/api/habits').json()['items'][0]['streak'], 2)
            self.assertEqual(mark(0, 3, False), 200)
            self.assertEqual(self.pc.get('/api/habits').json()['items'][0]['streak'], 1)
            self.pc.post(path+'/archive', json={'revision':4}).raise_for_status()
            self.assertEqual(mark(3, 5, False), 409)
            self.assertEqual(self.pc.get('/api/habits?day=2026-12-25').json()['week'][4]['planned'], 0)

    def test_input_and_isolation(self):
        self.assertEqual(self.pc.get('/api/habits').status_code, 403)
        row = self.create()
        for name, days, status in [('合成阅读',[0],409),('x',[1,1],422),('x',[7],422),(' ',[0],422)]:
            r = self.pc.post('/api/habits', json=dict(name=name, weekdays=days, time='19:00'))
            self.assertEqual(r.status_code, status)
        self.pc.post('/api/auth/register', json=dict(username='OtherLife', password='other-test-password')).raise_for_status()
        self.assertEqual(self.pc.get('/api/habits').status_code, 403)
        self.assertNotIn(row['id'], self.pc.get('/api/plugins').text)

    def test_timeline_and_revocation(self):
        self.create()
        self.enable('agenda')
        self.assertFalse(self.pc.get('/api/agenda').json()['items'])
        self.enable('agenda','ledger',status=403)
        self.enable('agenda','habits')
        due = self.today+'T19:20'
        data = dict(title='合成待办', due_at=due, time_points=[dict(label='签到', at=due),
                    dict(label='准备', at=self.today+'T18:00')])
        self.pc.post('/api/todos', json=data).raise_for_status()
        items = self.pc.get('/api/agenda').json()['items']
        self.assertEqual([r['kind'] for r in items], ['point', 'habit', 'todo'])
        self.assertEqual([r['conflict'] for r in items], [False, True, True])
        self.pc.post('/api/todos/'+items[2]['id']+'/complete').raise_for_status()
        self.assertFalse(any(r['conflict'] for r in self.pc.get('/api/agenda').json()['items']))
        self.pc.put('/api/plugins/habits', json=dict(enabled=False)).raise_for_status()
        self.enable('habits')
        self.assertFalse(self.pc.get('/api/agenda').json()['linked'])
        self.assertNotIn('合成阅读',self.pc.get('/api/agenda').text)

    def test_suggested_slots(self):
        self.enable('agenda')
        day = str(local_now().date()+timedelta(days=1))
        self.pc.post('/api/todos',json=dict(title='合成任务',due_at=day+'T10:15')).raise_for_status()
        slots = self.pc.get('/api/agenda?day='+day).json()['slots']
        self.assertIn('09:30',slots)
        self.assertNotIn('10:00',slots)
        self.assertNotIn('10:30',slots)

    def test_week_and_ai_data_minimisation(self):
        from backend.conversation_agent import TOOLS
        self.enable('weekly','habits',status=403)
        row = self.create()
        self.pc.put('/api/habits/'+row['id']+'/mark',json=dict(day=self.today,done=True,revision=1)).raise_for_status()
        self.enable('ledger')
        # Keep the excluded draft distinct from the confirmed expense under ledger deduplication.
        for draft, amount in ((True, '17.50'), (False, '26.10')):
            self.pc.post('/api/ledger/entries', json=dict(day=self.today, merchant='合成商家', amount=amount,
                                                        draft=draft, token=uuid4().hex)).raise_for_status()
        self.enable('weekly')
        self.assertNotIn('ledger', self.pc.get('/api/weekly').json()['current'])
        self.enable('diet')
        self.enable('weekly','habits','ledger','diet',agent=True)
        result = self.pc.get('/api/weekly').json()
        self.assertEqual(result['current']['ledger'], dict(expense=2610, income=0, count=1))
        self.assertEqual(result['current']['habits'], dict(planned=1,done=1))
        self.assertEqual(result['current']['diet'], dict(days=0,entries=0))
        self.assertEqual(len(result['current']['days']),len(result['previous']['days']))
        self.assertNotIn('合成',str(result))
        with account_scope(self.account):
            def read():
                return asyncio.run(TOOLS.dispatch({'id':uuid4().hex,'input':{}}, 'weekly_summary', {}))['current']
            self.assertNotIn('ledger',read())
            self.enable('ledger',agent=True)
            self.assertEqual(read()['ledger']['expense'],2610)
            self.assertNotIn('habits',read())
        self.pc.delete('/api/plugins/ledger').raise_for_status()
        self.assertNotIn('ledger', self.pc.get('/api/weekly').json()['current'])

    def test_export_meal_dedup_and_revocation(self):
        self.enable('diet')
        self.enable('weekly', 'diet')
        food = self.pc.post('/api/diet/foods', json=dict(name='隐私食物', basis='serving', kcal=220)).json()
        item = dict(food_id=food['id'], amount=1, unit='serving')
        draft = self.pc.post('/api/diet/drafts', json=dict(day=self.today, meal='lunch',items=[item,item])).json()
        self.pc.post('/api/diet/drafts/'+draft['id']+'/confirm',json={'expected_revision':1}).raise_for_status()
        path = '/api/weekly/export.md?day='+self.today
        report = self.pc.get(path)
        self.assertIn('attachment',report.headers['Content-Disposition'])
        self.assertIn('1 天，1 餐',report.text)
        self.assertNotIn('隐私食物',report.text)
        self.pc.put('/api/plugins/diet',json=dict(enabled=False)).raise_for_status()
        self.assertNotIn('饮食记录',self.pc.get(path).text)
        self.pc.put('/api/plugins/weekly',json=dict(enabled=False)).raise_for_status()
        self.assertEqual(self.pc.get(path).status_code,403)

    def test_week_boundary_and_future(self):
        self.enable('weekly')
        monday = datetime(2027,1,4,12,tzinfo=LOCAL_TZ)
        with patch('backend.api.weekly.local_now',return_value=monday):
            w = self.pc.get('/api/weekly').json()
            self.assertEqual(w['previous']['start'],'2026-12-28')
            self.assertEqual(w['previous']['end'],'2026-12-28')
            self.assertEqual(self.pc.get('/api/weekly?day=2027-01-11').status_code,422)

    def test_encrypted_habit_backup(self):
        row = self.create()
        self.pc.put('/api/habits/'+row['id']+'/mark',json=dict(day=self.today,done=True,revision=1)).raise_for_status()
        data = dict(categories=['habits'],password='private-test-pass')
        self.assertEqual(self.pc.post('/api/backup/export',json=dict(data,archive_format='compatible')).status_code,400)
        result = self.pc.post('/api/backup/export',json=data)
        result.raise_for_status()
        self.pc.post('/api/habits/'+row['id']+'/archive',json=dict(revision=2)).raise_for_status()
        files = {'file':('export.zip', result.content)}
        form = dict(password=data['password'],categories='["habits"]',mode='replace')
        self.pc.post('/api/backup/import',files=files,data=form).raise_for_status()
        restored = self.pc.get('/api/habits').json()['items'][0]
        self.assertTrue(restored['done'])
        self.assertIsNone(restored['stop'])
        self.assertGreater(restored['revision'],3)

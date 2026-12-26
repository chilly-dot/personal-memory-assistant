"""End-to-end tests against isolated local accounts, no deployed service."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from backend.tests import test_mobile_workspace as fixture
from backend import data_center as center
from backend.persistence.core_store import CoreStore
from backend.runtime_paths import account_scope


class DataCenterTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown, self)
        scope=account_scope(self.account)
        scope.__enter__()
        self.addCleanup(scope.__exit__,None,None,None)
        self.store=CoreStore()
        self.base='/api/mobile/workspace/records'
        self.root='/api/devices/recovery'
        self.key=Path(self.temp.name)/'synthetic.key'
        self.key.write_bytes(os.urandom(32))
        self.key.chmod(0o600)
        # Exercise encrypted portable recovery even on non-Windows CI.
        crypto=patch.object(center,'_codec',return_value=center.secret_protection._cloud_crypt)
        env=patch.dict(os.environ,PM_SECRET_KEY_FILE=str(self.key))
        for p in (env,crypto):
            p.start()
            self.addCleanup(p.stop)

    def pull(self,**params):
        return self.phone.get(self.base,params=dict(kind='notification',**params))

    def test_sparse_updates_create_delete_and_legacy(self):
        rows=[dict(id=str(i),title='old') for i in range(300)]
        self.store.replace('mobile_notifications',rows)
        base=self.pull().json()['snapshot']
        updated=[dict(id='1',title='changed'),*rows[2:],dict(id='new',title='new')]
        self.store.replace('mobile_notifications',updated)
        first=self.pull(known=base,delta=True,limit=2).json()
        self.assertTrue(first['delta'])
        self.assertEqual((first['changes_count'],first['total']),(3,300))
        self.assertEqual([r['id'] for r in first['items']],['1','new'])
        second=self.pull(known=base,delta=True,expected=first['snapshot'],offset=2,limit=2).json()
        self.assertEqual(second['items'],[dict(id='0',record=None,version='')])
        legacy=self.pull(known=base).json()
        self.assertEqual(len(legacy['items']),100)
        self.assertNotIn('delta',legacy)
        self.store.replace('mobile_notifications',updated[1:])
        self.assertEqual(self.pull(known=base,delta=True,expected=first['snapshot'],offset=2).status_code,409)
        self.assertEqual(self.pull(known=base,delta=True,offset=2).status_code,409)

    def test_expiry_and_clearing(self):
        for n in range(8):
            self.store.replace('mobile_notifications',[dict(id=str(i),n=n if not i else 1) for i in range(8)])
            stamp=self.pull().json()['snapshot']
            if not n:old=stamp
        with self.store.transaction() as db:
            self.assertEqual(db.execute('select count(*) from workspace_bases').fetchone()[0],6)
        self.assertNotIn('delta',self.pull(known=old,delta=True).json())
        self.store.replace('mobile_notifications',[])
        empty=self.pull(known=stamp,delta=True).json()
        self.assertEqual(empty['total'],0)
        self.assertTrue(all(row['record'] is None for row in empty['items']))

    def test_progress_scope_and_revocation(self):
        url='/api/mobile/progress'
        report=dict(scope='workspace',pending=2,conflicts=1)
        self.assertEqual(self.phone.post(url,json=report).status_code,200)
        self.assertEqual(self.phone.post(url,json={**report,'text':'never'}).status_code,422)
        self.assertEqual(self.phone.post(url,json={**report,'pending':0}).status_code,422)
        result=self.pc.get('/api/devices/center').json()
        self.assertEqual(result['reports'][0]['conflicts'],1)
        self.assertNotIn('token',str(result))
        self.assertEqual(self.phone.get('/api/devices/center').status_code,401)
        self.pc.delete('/api/devices/'+self.device['device_id']).raise_for_status()
        self.assertEqual(self.pc.get('/api/devices/center').json()['reports'],[])
        self.assertEqual(self.phone.post(url,json=report).status_code,401)

    def test_narrow_authority(self):
        code=self.pc.post('/api/devices/invitations').json()['code']
        device=self.phone.post('/api/mobile/claim',json={'code':code,'name':'OnlyTasks'}).json()
        self.pc.post('/api/devices/'+device['device_id']+'/approve',json={'verification':device['verification']}).raise_for_status()
        self.phone.headers['Authorization']='Bearer '+device['token']
        self.assertEqual(self.pull(delta=True).status_code,403)
        report=dict(scope='workspace',pending=0,conflicts=0)
        self.assertEqual(self.phone.post('/api/mobile/progress',json=report).status_code,403)
        self.assertEqual(self.phone.post('/api/mobile/progress',json={**report,'scope':'todos'}).status_code,200)

    def checkpoint(self):
        result=self.pc.post(self.root)
        self.assertEqual(result.status_code,200,result.text)
        return self.root+'/'+result.json()['id']

    def test_preview_race_selective_restore_and_undo(self):
        before=[dict(id='1',title='unique synthetic content')]
        self.store.replace('mobile_notifications',before)
        url=self.checkpoint()
        self.assertNotIn(b'unique synthetic content',center.points()[0].read_bytes())
        self.store.replace('mobile_notifications',[])
        plan=self.pc.get(url).json()
        self.assertEqual(plan['changes']['messages']['add'],1)
        req=dict(version=plan['version'],groups=['messages'],confirmed=True)
        self.assertEqual(self.pc.post(url,json={**req,'confirmed':False}).status_code,422)
        self.store.replace('mobile_reminders',[dict(id='2',title='other')])
        self.assertEqual(self.pc.post(url,json=req).status_code,409)
        req['version']=self.pc.get(url).json()['version']
        result=self.pc.post(url,json=req)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.store.read('mobile_notifications'),before)
        self.assertEqual(len(self.store.read('mobile_reminders')),1)
        undo=self.root+'/'+result.json()['guard']['id']
        req['version']=self.pc.get(undo).json()['version']
        self.pc.post(undo,json=req).raise_for_status()
        self.assertEqual(self.store.read('mobile_notifications'),[])

    def test_memory_and_todo_recovery_publishes_changes(self):
        op=fixture.WorkspaceTests.op(self)
        self.phone.post('/api/mobile/workspace/operations',json=op).raise_for_status()
        self.pc.post('/api/todos',json={'title':'阶段五合成任务'}).raise_for_status()
        url=self.checkpoint()
        self.store.replace('semantic.long',[])
        self.store.replace('todos',[])
        cursor=self.phone.get('/api/mobile/todos/changes').json()['cursor']
        plan=self.pc.get(url).json()
        self.pc.post(url,json=dict(version=plan['version'],groups=['todos','memory'],confirmed=True)).raise_for_status()
        self.assertEqual(len(self.phone.get('/api/mobile/todos/changes?after='+str(cursor)).json()['changes']),1)
        self.assertEqual(self.phone.get(self.base+'?kind=memory').json()['items'][0]['id'],op['item_id'])

    def test_corruption_and_account_boundary(self):
        url=self.checkpoint()
        path=center.points()[0]
        with account_scope(uuid4().hex):
            self.assertEqual(center.points(),[])
            other=center._root()/path.name
            other.parent.mkdir(parents=True)
            other.write_bytes(path.read_bytes())
            with self.assertRaises(center.HTTPException):
                center.recover(url.split('/')[-1])
        path.write_bytes(path.read_bytes()[:-3])
        self.assertEqual(self.pc.get(url).status_code,409)

    def test_restore_failure_rolls_back_and_retries(self):
        self.store.replace('mobile_notifications',[dict(id='original')])
        url=self.checkpoint()
        self.store.replace('mobile_notifications',[dict(id='after')])
        plan=self.pc.get(url).json()
        req=dict(version=plan['version'],groups=['messages'],confirmed=True)
        replace=CoreStore.replace
        def simulate_disk_error(store,key,rows):
            if key=='mobile_reminder_events':
                raise OSError('synthetic write error')
            return replace(store,key,rows)
        with patch.object(CoreStore,'replace',simulate_disk_error):
            with self.assertRaises(OSError):
                center.recover(url.split('/')[-1],plan['version'],['messages'])
        self.assertEqual(self.store.read('mobile_notifications'),[dict(id='after')])
        self.pc.post(url,json=req).raise_for_status()
        self.assertEqual(self.store.read('mobile_notifications'),[dict(id='original')])

    def test_no_protection_until_opt_in(self):
        self.pc.post('/api/devices/check-protection').raise_for_status()
        self.assertEqual(center.points(),[])
        self.pc.put(self.root+'/automatic',json={'enabled':True}).raise_for_status()
        self.pc.put(self.root+'/automatic',json={'enabled':False}).raise_for_status()
        with patch.object(center.time,'time',return_value=center.time.time()+87000):
            self.pc.post('/api/devices/check-protection').raise_for_status()
        self.assertEqual(len(center.points()),1)

    def test_automatic_and_rotation(self):
        self.assertFalse(self.pc.get('/api/devices/center').json()['automatic'])
        self.pc.put(self.root+'/automatic',json={'enabled':True}).raise_for_status()
        self.phone.get('/api/mobile/status').raise_for_status()
        self.assertEqual(len(center.points()),1)
        with patch.object(center.time,'time',return_value=center.time.time()+87000):
            self.pc.post('/api/devices/check-protection').raise_for_status()
        self.assertEqual(len(center.points()),2)
        self.pc.put(self.root+'/automatic',json={'enabled':False}).raise_for_status()
        for i in range(7):
            self.checkpoint()
        self.assertEqual(len(center.points()),7)

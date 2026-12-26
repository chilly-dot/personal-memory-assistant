"""Phase 4. Synthetic accounts only, including cross-version restore and sync."""
import asyncio
import hashlib
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException

from backend import plugins
from backend.api import backup
from backend.component_registry import OPTIONAL, BUILTINS, RECORD_BACKUPS
from backend.persistence.core_store import CoreStore
from backend.restore_merge import new_rows
from backend.runtime_paths import account_scope
from backend.tests import test_mobile_workspace as fixture
from backend.todo_sync import canonical


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkspaceTests.setUp(self)
        self.addCleanup(fixture.WorkspaceTests.tearDown, self)
        scope = account_scope(self.account)
        scope.__enter__()
        self.addCleanup(scope.__exit__, None, None, None)
        self.store = CoreStore()

    def enable(self, *ids):
        data = plugins.states()
        for pid in ids:
            root = plugins.package_root(pid)
            root.mkdir(parents=True, exist_ok=True)
            (root / 'view.html').write_text('<section></section>')
            data[pid] = dict(sha256=plugins.CATALOG[pid]['sha256'],enabled=True)
        plugins.save(data)

    def test_registry_and_legacy_pins(self):
        self.assertEqual(set(plugins.OFFICIAL), BUILTINS | {pid for group in OPTIONAL.values() for pid in group})
        self.assertLessEqual(RECORD_BACKUPS.keys(), plugins.OFFICIAL.keys())
        plugins.save({})
        path = plugins.profile()/'navigation.json'
        raw = b'{"classic":true,"pinned":["diet","ledger","career","missing","ppt"]}'
        path.write_bytes(raw)
        with patch.object(plugins,'states',wraps=plugins.states) as reads:
            response = plugins.listing()
            self.assertEqual(reads.call_count,1)
        self.assertEqual(response['navigation'].pinned,['life','career','ppt'])
        self.assertTrue(response['navigation'].classic)
        self.assertFalse(any(row['enabled'] for row in response['plugins']))
        self.assertEqual(path.read_bytes(),raw)

    def test_update_keeps_layout_not_grants(self):
        plugins.save({'inbox':dict(enabled=True,agent=True,hidden=True,sha256='old',rule={'auto':True}),
                      'minutes':dict(sources=['inbox'])})
        with patch.object(plugins,'inspect_package',return_value=('inbox',dict(sha256=plugins.CATALOG['inbox']['sha256']))), patch.object(plugins,'unpack'):
            plugins.install(None)
        data=plugins.states()
        self.assertTrue(data['inbox']['hidden'])
        self.assertFalse(data['inbox']['enabled'] or data['inbox']['agent'])
        self.assertNotIn('rule',data['inbox'])
        self.assertEqual(data['minutes']['sources'],[])

    def test_capabilities_and_revocation(self):
        status='/api/mobile/status'
        base='/api/mobile/workspace/records?kind='
        self.assertEqual(set(self.phone.get(status).json()['workspace_kinds']),{'memory','reminder','notification','event'})
        self.enable('diet')
        self.assertIn('weight',self.phone.get(status).json()['workspace_kinds'])
        token=self.phone.get(base+'weight').json()['snapshot']
        plugins.save({})
        self.assertEqual(self.phone.get(base+'weight&known='+token).status_code,403)
        self.assertEqual(self.phone.get(base+'reminder').status_code,200)

    def test_pages_and_transactional_cache(self):
        key='mobile_notifications'
        rows=[dict(id=str(i),title='记录'+str(i)) for i in range(201)]
        self.store.replace(key,rows)
        base='/api/mobile/workspace/records?kind=notification'
        first=self.phone.get(base).json()
        stamp=first['snapshot']
        self.assertEqual(stamp,hashlib.sha256(canonical(rows).encode()).hexdigest())
        self.assertEqual(first['next_offset'],100)
        self.assertEqual(self.phone.get(base+'&offset=200&expected='+stamp).json()['items'][0]['record'],rows[200])
        with patch('backend.mobile_workspace.canonical',side_effect=AssertionError):
            same=self.phone.get(base+'&known='+stamp).json()
        self.assertEqual((same['items'],same['unchanged'],same['total']),([],True,201))
        self.assertEqual(self.phone.get(base+'&known=invalid').status_code,422)
        with self.assertRaises(RuntimeError), self.store.transaction() as db:
            db.execute('DELETE FROM records WHERE collection=?',(key,))
            self.assertIsNone(db.execute('SELECT stamp FROM workspace_snapshots WHERE collection=?',(key,)).fetchone())
            raise RuntimeError('abort')
        self.assertTrue(self.phone.get(base+'&known='+stamp).json()['unchanged'])
        with self.store.transaction() as db:
            db.execute("UPDATE records SET body=? WHERE collection=? AND id='200'",(canonical(dict(id='200',title='变更')),key))
        self.assertEqual(self.phone.get(base+'&offset=100&expected='+stamp).status_code,409)
        after=self.phone.get(base+'&known='+stamp).json()
        self.assertFalse(after['unchanged'])
        self.store.replace(key,[])
        self.assertEqual(self.phone.get(base+'&known='+after['snapshot']).json()['total'],0)
        self.store.replace(key,rows)
        self.assertEqual(self.phone.get(base).json()['snapshot'],stamp)

    def test_old_meeting_merge_and_preview(self):
        self.enable('minutes')
        row=dict(id=uuid4().hex,day='2026-01-01',title='原名',summary='摘要',actions=[],revision=1,archived=False,links={})
        entries={'manifest.json':b'{"categories":["minutes"]}','minutes/records.json':json.dumps([row]).encode()}
        def restore():
            return asyncio.run(backup._import_entries(entries,{'minutes'},'merge'))
        self.assertEqual(restore()['imported']['minutes'],1)
        self.assertEqual(restore()['duplicates']['minutes'],1)
        row['title']='备份中的另一版'
        entries['minutes/records.json']=json.dumps([row]).encode()
        with patch.object(backup,'_read_zip',return_value=entries):
            preview=asyncio.run(backup.backup_preview(None,account_ids='[]'))
        self.assertEqual(preview['categories'][0]['conflicts'],1)
        self.assertEqual(restore()['conflicts'],{'minutes':1})
        self.assertEqual([r['title'] for r in self.store.read('meeting_minutes')],['原名'])
        plugins.save({})
        with self.assertRaises(HTTPException) as error:
            restore()
        self.assertEqual(error.exception.status_code,403)

    def test_legacy_subset_does_not_clear_newer_tables(self):
        self.enable('inbox')
        actions=[dict(id='m-a',action='ignore',automatic=False,created=1)]
        self.store.replace('inbox_actions',actions)
        asyncio.run(backup._import_entries({'inbox/records.json':b'{"inbox_manual":[]}'},{'inbox'},'replace'))
        self.assertEqual(self.store.read('inbox_actions'),actions)
        for bad in (b'{}',b'[]',b'{"inbox_manual":[],"unknown":[]}',b'{"inbox_actions":[]}'):
            with self.assertRaises(HTTPException):
                backup._extension_rows('inbox',bad)

    def test_source_collision_and_optional_fields(self):
        report={}
        old=dict(id='a',source_id='meeting:x',revision=2)
        rows=[dict(old,reference_memory_ids=[],revision=1),dict(id='b',source_id='meeting:x'),dict(id='c')]
        self.assertEqual(new_rows([old],rows,'todos',report),[dict(id='c')])
        self.assertEqual(report,dict(duplicates={'todos':1},conflicts={'todos':1}))

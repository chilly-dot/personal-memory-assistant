import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from backend import cloud_snapshot as snapshots


class Snapshots(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.state = self.root/'state'
        self.out = self.root/'archives'
        self.key = os.urandom(32)
        for directory in [self.state/'skills', self.state/'home', self.state/'data', self.out]:
            directory.mkdir(parents=True)
        self.data = self.state/'data'
        (self.data/'accounts.json').write_bytes(b'{"accounts":[{"username":"synthetic-owner"}]}')
        for name in ['devices.sqlite3','sessions.sqlite3','devices.sqlite3-wal','local-session.json']:
            (self.data/name).write_bytes(b'discard-on-recovery')
        self.image = self.data/'私人文件.png'
        self.image.write_bytes(os.urandom(1500000))
        self.db = self.data/'core.sqlite3'
        db = sqlite3.connect(self.db)
        with db:
            db.execute('CREATE TABLE items (text TEXT)')
            db.execute("INSERT INTO items VALUES ('private-record')")
        db.close()

    def create(self):
        self.assertEqual(snapshots.backup(self.state, self.out, self.root, self.key, keep=2),3)
        return sorted(self.out.glob('*.zip'))[-1]

    def test_real_roundtrip_and_retention(self):
        first = self.create()
        raw = first.read_bytes()
        for secret in [self.image.name.encode(), b'private-record', b'synthetic-owner', self.image.read_bytes()[:32]]:
            self.assertNotIn(secret,raw)
        restored = self.root/'restored'
        snapshots.restore(first,restored,self.key)
        self.assertEqual((restored/'data'/self.image.name).read_bytes(),self.image.read_bytes())
        self.assertEqual(sorted(p.name for p in (restored/'data').iterdir()),
                         sorted(['accounts.json','core.sqlite3',self.image.name]))
        db = sqlite3.connect(restored/'data/core.sqlite3')
        self.assertEqual(db.execute('SELECT * FROM items').fetchone(),('private-record',))
        db.close()
        with self.assertRaises(ValueError):
            snapshots.restore(first,restored,self.key)
        self.create()
        self.create()
        self.assertFalse(first.exists())
        self.assertEqual(len(list(self.out.glob('*.zip'))),2)

    def test_wrong_key_corruption_and_plaintext_fail_closed(self):
        archive = self.create()
        destination = self.root/'recovered'
        with self.assertRaises((RuntimeError,ValueError,zipfile.BadZipFile)):
            snapshots.restore(archive,destination,os.urandom(32))
        raw = bytearray(archive.read_bytes())
        raw[len(raw)//2] ^= 1
        archive.write_bytes(raw)
        with self.assertRaises(Exception):
            snapshots.restore(archive,destination,self.key)
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('manifest','{}')
        with self.assertRaises(ValueError):
            snapshots.restore(archive,destination,self.key)
        self.assertFalse(destination.exists())

    def test_recovery_never_reactivates_old_codes(self):
        import json
        path = self.data/'accounts.json'
        path.write_text('{"accounts":[{"mfa":{"seed":"sealed","recovery":["old-digest"]}}]}')
        restored = self.root/'recovered'
        snapshots.restore(self.create(), restored, self.key)
        data = json.loads((restored/'data/accounts.json').read_text())
        self.assertEqual(data['accounts'][0]['mfa'], {'seed':'sealed','recovery':[]})
        self.assertIn('old-digest',path.read_text())

    def test_corrupt_database_preserves_previous_verified_copy(self):
        previous = self.create()
        self.db.write_bytes(b'corrupted')
        with self.assertRaises(sqlite3.DatabaseError):
            self.create()
        self.assertEqual(list(self.out.iterdir()), [previous])

    def test_volume_guard_and_paths(self):
        proof = self.root/'proof'
        proof.write_text(str(self.state.stat().st_dev))
        snapshots.check_volume(self.state, proof)
        proof.write_text('unmounted')
        with self.assertRaises(RuntimeError):
            snapshots.check_volume(self.state, proof)
        for path in ('../outside','data/../outside','/outside',r'data\other'):
            with self.assertRaises(ValueError):
                snapshots.validate_name(path)

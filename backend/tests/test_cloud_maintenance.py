"""Host orchestration tests. No real docker process, administrator or cloud connection."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deploy.cloud import maintenance as host


class Maintenance(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.volume = self.root/'volume'
        self.volume.mkdir()
        self.state = self.volume/'state'
        self.keys = self.volume/'secrets'
        self.device = self.volume.stat().st_dev
        self.enterContext(patch.multiple(host, VOLUME=self.volume, STATE=self.state, KEYS=self.keys,
                                        ARCHIVES=self.root/'archives', HERE=self.root))
        self.enterContext(patch.object(os,'chown',create=True))
        self.enterContext(patch.object(host.subprocess,'check_output',return_value=b''))
        self.compose = self.enterContext(patch.object(host,'compose',return_value='synthetic-app'))

    def test_unmounted_volume_rejected(self):
        with self.assertRaises(SystemExit):
            host.require_luks()
        self.assertFalse(self.state.exists())

    def test_fresh_install_idempotent_and_missing_key_refused(self):
        host.initialize(self.device,None)
        master = (self.keys/'master.key').read_bytes()
        backup = (self.keys/'backup.key').read_bytes()
        self.assertNotEqual(master,backup)
        host.initialize(self.device,None)
        self.assertEqual((self.keys/'master.key').read_bytes(),master)
        (self.keys/'backup.key').chmod(0o600)
        (self.keys/'backup.key').unlink()
        with self.assertRaises(SystemExit):
            host.initialize(self.device,None)

    def test_copy_without_overwriting_or_changing_old_data(self):
        old = self.root/'old'
        for name in ['secrets','state/data','state/skills','state/home']:
            (old/name).mkdir(parents=True)
        (old/'secrets/master.key').write_bytes(os.urandom(32))
        (old/'state/data/accounts.json').write_text('{"accounts":[]}')
        before = host.hashes(old)
        host.initialize(self.device,old)
        self.assertEqual(host.hashes(old), before)
        self.assertEqual(host.hashes(old/'state'),host.hashes(self.state))
        self.assertEqual((old/'secrets/master.key').read_bytes(),(self.keys/'master.key').read_bytes())
        with self.assertRaises(SystemExit):
            host.initialize(self.device,old)

    def test_failed_snapshot_restarts_service_and_preserves_live_state(self):
        host.initialize(self.device,None)
        (self.state/'data/test').write_bytes(b'synthetic')
        with patch.object(host,'copy_state',side_effect=OSError('out of space')):
            with self.assertRaises(OSError):
                host.scheduled()
        self.assertEqual(self.compose.call_args.args, ('start','app'))
        self.assertEqual((self.state/'data/test').read_bytes(),b'synthetic')
        self.assertEqual(list((self.volume/'snapshot').iterdir()),[])

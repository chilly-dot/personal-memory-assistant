import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import secret_protection as protection,mobile_backup,mobile_workspace
from backend.persistence.core_store import CoreStore

class CloudKeyTests(unittest.TestCase):
    def test_encryption_authentication_and_wrong_key_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'master.key';path.write_bytes(os.urandom(32))
            env={'PM_SECRET_KEY_FILE':str(path)}
            with patch.dict(os.environ,env):
                source={'llm':{'api_key':'synthetic-credential-only','model':'synthetic-model'}}
                sealed=protection.transform(source)
                self.assertTrue(sealed['llm']['api_key'].startswith(protection.CLOUD_PREFIX))
                self.assertNotIn(source['llm']['api_key'],json.dumps(sealed))
                self.assertEqual(protection.transform(sealed,decrypt=True),source)
                path.write_bytes(os.urandom(32))
                wrong=protection.transform(sealed,decrypt=True)
                self.assertEqual(wrong['llm']['api_key'],'');self.assertTrue(wrong['llm']['key_protection_error'])
                self.assertEqual(source['llm']['api_key'],'synthetic-credential-only')
    def test_invalid_master_key_stops_save(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'bad';p.write_bytes(b'short')
            with patch.dict(os.environ,{'PM_SECRET_KEY_FILE':str(p)}):
                with self.assertRaises(RuntimeError):protection.transform({'llm':{'api_key':'synthetic'}})

class MobileBackupTests(unittest.TestCase):
    def test_roundtrip_preserves_plan_and_rejects_invalid_payload(self):
        with tempfile.TemporaryDirectory() as folder:
            store=CoreStore(Path(folder)/'one')
            row={'id':'a'*32,'title':'合成吃饭提醒','time':'12:00','weekdays':[0,1,2,3,4,5,6],'enabled':True,'timezone':'Asia/Shanghai'}
            store.replace('mobile_reminders',[row])
            raw=mobile_backup.export(store);value=mobile_backup.validate(raw)
            target=CoreStore(Path(folder)/'two');self.assertEqual(mobile_backup.restore(target,value,'merge'),1)
            self.assertEqual(mobile_backup.restore(target,value,'merge'),0)
            self.assertEqual(target.read('mobile_reminders'),[row])
            bad=json.loads(raw);bad['collections']['mobile_reminders'][0]['time']='99:99'
            with self.assertRaises(ValueError):mobile_backup.validate(json.dumps(bad))
            self.assertNotIn('token',raw.decode())

class CloudConfigurationTests(unittest.TestCase):
    def test_bootstrap_is_interactive_and_server_has_no_published_backend_port(self):
        root=Path(__file__).resolve().parents[2]
        # Repository-level operational checks complement, not replace, a real
        # Linux image build and public HTTPS deployment acceptance.
        compose=(root/'deploy/cloud/compose.yml').read_text('utf-8')
        app=compose.split('  gateway:')[0]
        self.assertNotIn('ports:',app);self.assertIn('read_only: true',app)
        self.assertIn('10001:10001',app)
        docker=(root/'deploy/cloud/Dockerfile').read_text('utf-8')
        self.assertIn('PM_ALLOW_REGISTRATION=0',docker)
        self.assertIn('PM_TEAM_PREWARM=off',docker)
        self.assertIn('"--workers","1"',docker)

class BackupIdentityMigrationTests(unittest.TestCase):
    def test_old_pc_backup_can_migrate_without_weakening_cloud_login_password(self):
        from backend import accounts,cloud_admin
        from fastapi import HTTPException
        import hashlib
        with tempfile.TemporaryDirectory() as folder,patch('backend.accounts.ROOT_DATA_DIR',Path(folder)):
            record=accounts.register('SyntheticMigration','new-cloud-password')
            old='old-password'
            proof=accounts.digest(old,hashlib.sha256(b'personal-memory-backup-v1:SyntheticMigration').digest())
            identity={'username':record['username'],'backup_verifier':proof}
            with self.assertRaises(HTTPException):accounts.matching_account(identity)
            cloud_admin.link_backup(record,old)
            after=accounts.matching_account(identity)
            self.assertTrue(accounts.verify(after,'new-cloud-password'))
            self.assertFalse(accounts.verify(after,old))
            with self.assertRaises(HTTPException):accounts.matching_account({**identity,'username':'OtherAccount'})

import os,shutil,sqlite3,ssl,tempfile,unittest,subprocess
import asyncio,sys,json
from pathlib import Path
from unittest.mock import patch,AsyncMock
from fastapi.testclient import TestClient
from backend import server_mode,server_sessions,team_server,deployment_checks,accounts,collaboration
from backend.tests import test_teams as fixtures

class PermissionTests(unittest.TestCase):
    setUp=fixtures.TeamTests.setUp
    tearDown=fixtures.TeamTests.tearDown
    join=fixtures.TeamTests.join

    def test_viewer_is_rejected_before_parsing_and_memory_lookup(self):
        self.join(role='viewer')
        with patch('backend.api.importer._extract_text_bytes',side_effect=AssertionError('must not parse')):
            r=self.b.post(f'/api/teams/spaces/{self.space}/upload',files={'file':('data.txt',b'private')})
        self.assertEqual(r.status_code,403)
        with patch('backend.memory.semantic_memory.list_all',AsyncMock(side_effect=AssertionError('must not read private memory'))):
            r=self.b.post(f'/api/teams/spaces/{self.space}/share-memory',json={'memory_id':'example'})
        self.assertEqual(r.status_code,403)

    def test_sessions_are_scoped_and_revoking_other_browser_does_not_log_out_current(self):
        other=TestClient(fixtures.app,base_url='https://team.test');self.addCleanup(other.close)
        other.post('/api/auth/login',json={'username':'Alice','password':'synthetic-password-123'})
        rows=self.a.get('/api/auth/sessions').json()['sessions'];self.assertEqual(len(rows),2)
        self.assertEqual(self.a.get('/api/auth/sessions',headers={'X-PM-Account':self.ids[1]}).status_code,409)
        self.assertEqual(sum(r['current'] for r in rows),1)
        text=str(rows)
        self.assertNotIn(self.a.cookies.get(accounts.COOKIE),text)
        foreign=self.b.get('/api/auth/sessions').json()['sessions'][0]['id']
        self.assertEqual(self.a.delete('/api/auth/sessions/'+foreign).status_code,404)
        target=next(r['id'] for r in rows if not r['current'])
        self.assertEqual(self.a.delete('/api/auth/sessions/'+target,headers={'X-PM-Account':self.ids[1]}).status_code,409)
        self.assertFalse(self.a.delete('/api/auth/sessions/'+target).json()['current_revoked'])
        self.assertFalse(other.get('/api/auth/session').json()['authenticated'])
        self.assertTrue(self.a.get('/api/auth/session').json()['authenticated'])
        current=self.a.get('/api/auth/sessions').json()['sessions'][0]['id']
        self.assertTrue(self.a.delete('/api/auth/sessions/'+current).json()['current_revoked'])
        self.assertEqual(self.a.get('/api/teams').status_code,401)

    def test_readiness_is_admin_only_read_only_and_hides_paths(self):
        self.join(role='viewer');url=f'/api/teams/organizations/{self.org}/readiness'
        self.assertEqual(self.b.get(url).status_code,403);self.assertEqual(self.e.get(url).status_code,404)
        member=f'/api/teams/organizations/{self.org}/members/{self.ids[1]}'
        self.a.patch(member,json={'role':'editor'});self.assertEqual(self.b.get(url).status_code,403)
        self.a.patch(member,json={'role':'admin'});self.assertEqual(self.b.get(url).status_code,200)
        with sqlite3.connect(self.root/'teams.sqlite3') as db:db.execute('PRAGMA user_version=3')
        db.close()
        before=(self.root/'teams.sqlite3').read_bytes();r=self.a.get(url)
        self.assertEqual(r.status_code,200);self.assertTrue(r.json()['ready']);self.assertNotIn(str(self.root),r.text)
        # Authorization may open the existing DB, but readiness itself never writes.
        self.assertEqual(before,(self.root/'teams.sqlite3').read_bytes())
        with patch('backend.deployment_checks.shutil.disk_usage',return_value=type('Disk',(),{'free':0})()):
            self.assertEqual(self.a.get(url).status_code,503)

    def test_bounded_credentials_and_security_headers(self):
        r=self.a.post('/api/auth/login',json={'username':'Alice','password':'x'*129});self.assertEqual(r.status_code,422)
        r=self.a.get('/health');self.assertEqual(r.headers['x-frame-options'],'SAMEORIGIN')
        self.assertEqual(r.headers['x-content-type-options'],'nosniff');self.assertIn("frame-ancestors 'self'",r.headers['content-security-policy'])
        self.assertEqual(self.a.get('/resume/').headers['x-frame-options'],'SAMEORIGIN')

class DeploymentTests(unittest.TestCase):
    def test_invalid_configuration_blocks_startup_before_warmup(self):
        from backend.main import app,app_lifespan
        async def run():
            async with app_lifespan(app):pass
        with patch.dict(os.environ,{'PM_SERVER_MODE':'1','PM_SERVER_ORIGINS':''}),patch('backend.team_semantic_warmup.start') as start:
            with self.assertRaises(ValueError):asyncio.run(run())
            start.assert_not_called()
    def test_invalid_allowed_origins_fail_closed(self):
        for url in ('','http://team.test','https://team.test/path','https://a:b@team.test','https://*.test','https://team.test?q=secret','https://team.test:bad'):
            with patch.dict(os.environ,{'PM_SERVER_MODE':'1','PM_SERVER_ORIGINS':url}):
                with self.assertRaises(ValueError):server_mode.validate_configuration()
        with patch.dict(os.environ,{'PM_SERVER_MODE':'1','PM_SERVER_ORIGINS':'https://team.test'}):server_mode.validate_configuration()

    def test_readiness_does_not_create_missing_dbs_and_detects_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);before=list(root.iterdir());self.assertTrue(deployment_checks.readiness(root)['ready']);self.assertEqual(list(root.iterdir()),before)
            (root/'teams.sqlite3').write_bytes(b'broken');self.assertFalse(deployment_checks.readiness(root)['ready'])
            self.assertEqual((root/'teams.sqlite3').read_bytes(),b'broken')
            (root/'teams.sqlite3').unlink()
            with sqlite3.connect(root/'teams.sqlite3') as db:db.execute('CREATE TABLE unrelated (id TEXT)')
            db.close()
            self.assertFalse(deployment_checks.readiness(root)['ready'])

    @unittest.skipUnless(shutil.which('openssl'),'OpenSSL not installed')
    def test_actual_certificate_hostname_and_key_validation_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            cert,key=team_server.certificate(Path(tmp),'192.168.44.12')
            info=deployment_checks.certificate_check(cert,key,'192.168.44.12')
            self.assertTrue(info['valid']);self.assertFalse(info['network_access'])
            with self.assertRaises(ssl.SSLError):deployment_checks.certificate_check(cert,key,'192.168.44.13')
            with self.assertRaises((ssl.SSLError,OSError)):deployment_checks.certificate_check(cert,cert,'192.168.44.12')
            expired=Path(tmp)/'expired.crt'
            # Negative -days is rejected by newer OpenSSL versions. Use the
            # long-supported CA date options instead, without changing clocks,
            # trusting a bad certificate, or adding a certificate dependency.
            ca=Path(tmp)/'test-ca';ca.mkdir()
            (ca/'index.txt').write_text('',encoding='ascii')
            (ca/'serial.txt').write_text('01\n',encoding='ascii')
            config=ca/'openssl.cnf'
            config.write_text('[ca]\ndefault_ca=test\n[test]\n'
                'database=index.txt\nnew_certs_dir=.\nserial=serial.txt\n'
                'default_md=sha256\npolicy=policy\nx509_extensions=server\n'
                '[policy]\ncommonName=supplied\n[server]\n'
                'basicConstraints=critical,CA:TRUE\n'
                'keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign,cRLSign\n'
                'extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\n'
                # OpenSSL 1.1 does not add a subject key identifier to the
                # original self-signed certificate automatically. AKI is
                # optional here; the expiry check must reach verification.
                'authorityKeyIdentifier=keyid\n'
                'subjectAltName=IP:192.168.44.12\n',encoding='ascii')
            subprocess.run([shutil.which('openssl'),'ca','-batch','-notext',
                '-config',str(config),'-cert',str(cert),'-keyfile',str(key),
                '-ss_cert',str(cert),'-startdate','20000101000000Z',
                '-enddate','20000102000000Z','-out',str(expired)],
                cwd=ca,check=True,capture_output=True,timeout=30)
            with self.assertRaises(ssl.SSLCertVerificationError) as error:
                deployment_checks.certificate_check(expired,key,'192.168.44.12')
            self.assertEqual(error.exception.verify_code,10) # certificate expired
            root=Path(tmp)/'data';root.mkdir()
            before={p.relative_to(tmp).as_posix():p.read_bytes() for p in Path(tmp).rglob('*') if p.is_file()}
            with patch.dict(os.environ,{'SSLKEYLOGFILE':str(Path(tmp)/'must-not-create.log')}),patch.object(sys,'argv',['team_server','--lan-ip','192.168.44.12','--data-dir',str(root),'--cert',str(cert),'--key',str(key),'--check']),patch('builtins.print') as output:
                team_server.main()
                self.assertTrue(json.loads(output.call_args.args[0])['configuration_valid'])
            self.assertEqual(before,{p.relative_to(tmp).as_posix():p.read_bytes() for p in Path(tmp).rglob('*') if p.is_file()})

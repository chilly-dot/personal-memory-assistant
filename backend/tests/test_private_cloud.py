"""Synthetic TestClient sessions, temporary state and randomly generated test keys only."""
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import accounts, agent_policy, cloud_security as security, server_sessions
from backend.tests import test_teams as fixtures
from backend.api import backup


class PrivateCloud(unittest.TestCase):
    setUp = fixtures.TeamTests.setUp
    tearDown = fixtures.TeamTests.tearDown
    password = 'synthetic-password-123'

    def private(self):
        key = self.root / 'master.key'
        key.write_bytes(os.urandom(32))
        key.chmod(0o600)
        p = patch.dict(os.environ, PM_SECRET_KEY_FILE=str(key), PM_CLOUD_SCHEDULER='1',
                       PM_ALLOW_REGISTRATION='1')
        p.start()
        self.patches.append(p)
        self.other = TestClient(fixtures.app, base_url='https://team.test')
        self.addCleanup(self.other.close)

    def factor(self, action, code='', client=None, password=None):
        return (client or self.a).post('/api/auth/factor', json=dict(
            password=password or self.password, action=action, code=code))

    def login(self, code='', client=None):
        return (client or self.other).post('/api/auth/login', json=dict(
            username='Alice', password=self.password, code=code))

    def enroll(self):
        import base64
        response = self.factor('setup')
        self.assertEqual(response.status_code, 200)
        secret = response.json()['secret']
        seed = base64.b32decode(secret)
        self.assertNotIn(seed, (self.root / 'sessions.sqlite3').read_bytes())
        code = security.totp(seed, int(time.time())//30)
        enabled = self.factor('enable', code)
        self.assertEqual(enabled.status_code, 200)
        codes = enabled.json()['recovery_codes']
        self.assertEqual(len(set(codes)), 8)
        raw = (self.root / 'accounts.json').read_text()
        for value in [secret, seed.hex(), *codes]:
            self.assertNotIn(value, raw)
            self.assertNotIn(value, self.a.get('/api/auth/sessions').text)
        return seed, code, codes

    def test_binding_replay_recovery_and_session_rotation(self):
        self.private()
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(self.factor('setup', password='incorrect').status_code, 401)
        self.factor('setup')
        self.assertEqual(self.factor('enable', '000000', self.other).status_code, 409)
        previous = self.a.cookies.get(accounts.COOKIE)
        seed, code, codes = self.enroll()
        self.assertIsNone(server_sessions.authenticate(previous))
        self.assertEqual(self.other.get('/api/auth/sessions').status_code, 401)
        self.assertEqual(self.login().headers['X-PM-MFA'], 'required')
        self.assertEqual(self.login(code).status_code, 401)
        with patch('backend.cloud_security.time.time', return_value=time.time()+31):
            current = security.totp(seed, int(time.time())//30)
            self.assertEqual(self.login(current).status_code, 200)
            self.assertEqual(self.login(current).status_code, 401)
        self.assertEqual(self.login(codes[0]).status_code, 200)
        self.assertEqual(self.login(codes[0]).status_code, 401)
        self.assertEqual(self.factor('disable','bad').status_code, 401)
        self.assertEqual(self.factor('disable', codes[1]).status_code, 200)
        self.assertEqual(self.other.get('/api/auth/sessions').status_code, 401)
        self.assertEqual(self.login().status_code, 200)
        self.assertNotIn('恢复码', self.b.get('/api/auth/sessions').text)

    def test_single_use_even_for_concurrent_requests(self):
        self.private()
        _, _, codes = self.enroll()
        def attempt(_):
            with TestClient(fixtures.app, base_url='https://team.test') as c:
                return self.login(codes[0], c).status_code
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(attempt, range(2))), [200,401])

    def test_private_defaults_validation_redaction_and_owner(self):
        self.private()
        self.assertFalse(self.other.get('/api/auth/session').json()['registration_enabled'])
        self.assertEqual(self.other.post('/api/auth/register', json=dict(username='New',password=self.password)).status_code,403)
        self.assertEqual(self.factor('setup',client=self.other).status_code,401)
        body = dict(action='setup',password=self.password)
        self.assertEqual(self.a.post('/api/auth/factor',json=body,headers={'X-PM-Account':self.ids[1]}).status_code,409)
        self.assertEqual(self.a.post('/api/auth/factor',json=body,headers={'Origin':'https://other.test'}).status_code,403)
        invalid = self.factor('setup', password=self.password*10)
        self.assertEqual(invalid.status_code,422)
        self.assertNotIn(self.password, invalid.text)
        self.assertEqual(self.other.post('/api/auth/login',json=dict(username='Alice',password='wrong')).status_code,401)
        self.assertIn('密码验证失败',self.a.get('/api/auth/sessions').text)
        self.assertNotIn('密码验证失败',self.b.get('/api/auth/sessions').text)
        for fmt, pwd in [('compatible',self.password),('encrypted','weak')]:
            with self.assertRaises(HTTPException):
                backup._validate_export(backup.ExportRequest(categories=['memory'],archive_format=fmt,password=pwd))
        self.assertIsNone(backup.auto_backup())

    def test_cloud_attachment_isolation_and_remote_logout(self):
        self.private()
        data = b'synthetic private file'
        upload = self.a.post('/api/attachments/upload',files={'file':('personal.txt',data)}).json()
        path = '/api/attachments/' + upload['file_id']
        self.assertEqual(self.a.get(path).content, data)
        self.assertEqual(self.other.get(path).status_code,401)
        for method, suffix in [('GET',''), ('GET','/name'), ('DELETE','')]:
            self.assertEqual(self.b.request(method,path+suffix).status_code,404)
        self.assertEqual(self.login().status_code,200)
        sid = next(s['id'] for s in self.a.get('/api/auth/sessions').json()['sessions'] if not s['current'])
        self.assertEqual(self.a.delete('/api/auth/sessions/'+sid).status_code,200)
        self.assertEqual(self.other.get(path).status_code,401)
        self.assertEqual(self.a.get(path).content, data)

    def test_pairing_code_is_not_in_security_log(self):
        self.private()
        invite = self.a.post('/api/devices/invitations').json()
        history = self.a.get('/api/auth/sessions').text
        self.assertIn('创建手机配对邀请', history)
        self.assertNotIn(invite['code'], history)
        self.assertNotIn('创建手机配对邀请', self.b.get('/api/auth/sessions').text)

    def test_cloud_manual_export_hides_names_and_factor_and_restores(self):
        import json
        self.private()
        self.enroll()
        filename = 'private-photo-description.txt'
        self.a.post('/api/attachments/upload',files={'file':(filename,b'private-contents')})
        r = self.a.post('/api/backup/export',json=dict(categories=['memory'],password=self.password))
        self.assertEqual(r.status_code,200)
        self.assertNotIn(filename.encode(), r.content)
        self.assertNotIn(b'memory/attachments', r.content)
        contents = backup._read_archive(r.content,self.password)
        self.assertTrue(any(name.endswith(filename) for name in contents))
        ident = backup._read_archive(contents['protected-account.zip'],self.password)
        self.assertEqual(set(json.loads(ident['identity.json'])), {'username','backup_verifier'})
        restored = self.a.post('/api/backup/import',files={'file':('export.zip',r.content)},
                               data=dict(categories='["memory"]',password=self.password))
        self.assertEqual(restored.status_code,200,restored.text)
        self.assertTrue(self.a.get('/api/auth/sessions').json()['mfa_enabled'])

    def test_expiry_and_fail_closed_missing_key(self):
        self.private()
        self.factor('setup')
        with patch('backend.cloud_security.time.time', return_value=time.time()+601):
            self.assertEqual(self.factor('enable','000000').status_code,409)
        self.enroll()
        (self.root/'master.key').write_bytes(os.urandom(32))
        with TestClient(fixtures.app, base_url='https://team.test', raise_server_exceptions=False) as c:
            self.assertGreaterEqual(self.login('000000',c).status_code,400)
            self.assertFalse(c.get('/api/auth/session').json()['authenticated'])


class AgentPolicy(unittest.TestCase):
    def test_public_queries_and_untrusted_egress(self):
        task = {'input': {'text':'搜索公开资料', 'permission':'full'}}
        with patch.dict(os.environ, PM_SERVER_MODE='1'):
            self.assertFalse(agent_policy.network_review(task,'web_search',{'query':'公开资料'}))
            self.assertTrue(agent_policy.network_review(task,'web_search',{'query':'陌生内容'}))
            task['external_risks'] = [{'tool':'read_image'}]
            self.assertTrue(agent_policy.network_review(task,'web_search',{'query':'公开资料'}))
            self.assertTrue(agent_policy.network_review(task,'start_job',{'research':True}))

    def test_dynamic_code_reference_vector(self):
        self.assertEqual(security.totp(b'12345678901234567890',1), '287082')

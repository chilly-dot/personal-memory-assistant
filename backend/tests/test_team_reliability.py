"""Encrypted archive, atomic restore, authorization and operational privacy regressions."""
import io
import json
import sqlite3
import time
import unittest
import zipfile
from contextlib import closing
from unittest.mock import patch
import pyzipper
from backend.tests import test_teams as fixtures
from backend import collaboration as teams, team_backups as backup, team_operations as ops
from backend.runtime_paths import account_scope

SECRET='synthetic-backup-password'


class ReliabilityTests(unittest.TestCase):
    setUp=fixtures.TeamTests.setUp
    tearDown=fixtures.TeamTests.tearDown
    join=fixtures.TeamTests.join
    publish=fixtures.TeamTests.publish

    def export(self,client=None,spaces=None):
        r=(client or self.a).post(f'/api/teams/organizations/{self.org}/backups/export',json={'password':SECRET,'space_ids':spaces or []})
        self.assertEqual(r.status_code,200,r.text[:200] if r.status_code!=200 else '')
        return r.content

    def preview(self,raw,client=None,secret=SECRET):
        return (client or self.a).post('/api/teams/backups/preview',files={'file':('backup.zip',raw)},data={'password':secret})

    def restore(self,token,client=None,**extra):
        return (client or self.a).post('/api/teams/backups/restore',json={'preview_id':token,'password':SECRET,'name':'Recovered copy','confirmed':True,**extra})

    def counts(self):
        with teams.transaction() as db:
            return tuple(db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('organizations','documents','files','members','team_restores','document_origins'))

    def rewrite(self,raw,change):
        with pyzipper.AESZipFile(io.BytesIO(raw)) as z:
            z.setpassword(SECRET.encode()); values={n:z.read(n) for n in z.namelist()}
        change(values)
        out=io.BytesIO()
        with pyzipper.AESZipFile(out,'w',encryption=pyzipper.WZ_AES,compression=pyzipper.ZIP_DEFLATED) as z:
            z.setpassword(SECRET.encode());z.setencryption(pyzipper.WZ_AES,nbits=256)
            for name,value in values.items():z.writestr(name,value)
        return out.getvalue()

    def test_encrypted_snapshot_has_no_credentials_and_no_preview_business_writes(self):
        self.publish(body='PRIVATE-SYNTHETIC-CONTENT')
        raw=self.export();self.assertNotIn(b'PRIVATE-SYNTHETIC-CONTENT',raw)
        before=self.counts();r=self.preview(raw);self.assertEqual(r.status_code,200,r.text);self.assertEqual(before,self.counts())
        with pyzipper.AESZipFile(io.BytesIO(raw)) as z:
            self.assertTrue(all(i.wz_aes_strength==3 for i in z.infolist()))
            z.setpassword(SECRET.encode());data=json.loads(z.read('data.json'))
            self.assertNotIn('members',data);self.assertNotIn('accounts',data)
        staging=self.root/'profiles'/self.ids[0]/'team-backup-staging'/r.json()['preview_id']
        self.assertEqual({p.name for p in staging.iterdir()},{'archive.zip','preview.json'})
        self.assertNotIn(SECRET.encode(),b''.join(p.read_bytes() for p in staging.iterdir()))

    def test_copy_restore_files_search_and_owner_only(self):
        self.join(role='editor');doc=self.publish(self.b)
        with account_scope(self.ids[0]):teams.save_document(self.space,'attachment','unique restoration radar',file=('example.txt',b'original attachment'))
        original=self.counts();r=self.preview(self.export(),self.e);self.assertEqual(r.status_code,200,r.text)
        result=self.restore(r.json()['preview_id'],self.e);self.assertEqual(result.status_code,200,result.text)
        org=result.json()['organization_id'];self.assertNotEqual(org,self.org)
        self.assertEqual(self.a.get(f'/api/teams/documents/{doc["id"]}').status_code,200)
        self.assertEqual(self.b.get(f'/api/teams/organizations/{org}/members').status_code,404)
        with teams.transaction() as db:
            members=db.execute('SELECT account,role FROM members WHERE org=?',(org,)).fetchall()
            self.assertEqual([tuple(r) for r in members],[(self.ids[2],'owner')])
            files=db.execute('SELECT content FROM files WHERE id NOT IN (SELECT id FROM files WHERE document IN (SELECT d.id FROM documents d JOIN spaces s ON s.id=d.space WHERE s.org=?))',(self.org,)).fetchall()
            self.assertEqual(files[0][0],b'original attachment')
            self.assertEqual(db.execute('SELECT count(*) FROM document_origins').fetchone()[0],2)
        space=result.json()['space_ids'][0]
        self.assertEqual(len(self.e.get(f'/api/teams/spaces/{space}/search?q=restoration').json()['results']),1)
        self.assertEqual(self.counts()[0],original[0]+1)

    def test_duplicate_confirmation_is_idempotent_after_staging_removed(self):
        token=self.preview(self.export()).json()['preview_id'];first=self.restore(token);before=self.counts();second=self.restore(token)
        self.assertEqual(first.json()['organization_id'],second.json()['organization_id']);self.assertTrue(second.json()['already_restored']);self.assertEqual(before,self.counts())

    def test_atomic_failure_rolls_back_every_business_table(self):
        self.publish();token=self.preview(self.export()).json()['preview_id'];before=self.counts()
        real=teams.audit
        def fail(db,org,action,target,**details):
            if action=='backup.restore':raise sqlite3.OperationalError('synthetic disk failure')
            return real(db,org,action,target,**details)
        with account_scope(self.ids[0]),patch.object(teams,'audit',side_effect=fail):
            with self.assertRaises(sqlite3.OperationalError):backup.restore(token,SECRET,'copy')
        self.assertEqual(before,self.counts());self.assertEqual(self.restore(token).status_code,200)

    def test_viewer_editor_and_outsider_cannot_export_or_diagnose(self):
        for role in ('viewer','editor'):
            if role=='viewer':self.join(role=role)
            else:self.a.patch(f'/api/teams/organizations/{self.org}/members/{self.ids[1]}',json={'role':role})
            for suffix,method in (('/backups/export','post'),('/diagnostics','get'),('/diagnostics/export','get')):
                r=getattr(self.b,method)(f'/api/teams/organizations/{self.org}'+suffix,**({'json':{'password':SECRET}} if method=='post' else {}));self.assertEqual(r.status_code,403)
        self.assertEqual(self.e.get(f'/api/teams/organizations/{self.org}/diagnostics').status_code,404)

    def test_admin_can_backup_but_revocation_during_encryption_prevents_delivery(self):
        self.join(role='admin');self.export(self.b)
        original=pyzipper.AESZipFile.writestr;changed=False
        def revoke(z,*a,**kw):
            nonlocal changed
            value=original(z,*a,**kw)
            if not changed:
                changed=True
                with account_scope(self.ids[0]):teams.change_member(self.org,self.ids[1],'viewer')
            return value
        with patch.object(pyzipper.AESZipFile,'writestr',revoke):
            r=self.b.post(f'/api/teams/organizations/{self.org}/backups/export',json={'password':SECRET})
        self.assertEqual(r.status_code,403)

    def test_wrong_password_corruption_and_plain_zip_rejected(self):
        raw=self.export();before=self.counts()
        for value,secret in ((raw,'wrong-password-value'),(raw[:70],SECRET),(b'garbage',SECRET)):
            self.assertEqual(self.preview(value,secret=secret).status_code,422)
        output=io.BytesIO()
        with zipfile.ZipFile(output,'w') as z:z.writestr('manifest.json','{}');z.writestr('data.json','{}')
        self.assertEqual(self.preview(output.getvalue()).status_code,422);self.assertEqual(before,self.counts())

    def test_path_traversal_and_checksum_tampering_rejected(self):
        raw=self.export()
        for change in (lambda v:v.update({'../evil.txt':b'x'}),lambda v:v.update({'data.json':b'{}'})):
            self.assertEqual(self.preview(self.rewrite(raw,change)).status_code,422)
        self.assertFalse((self.root/'evil.txt').exists())

    def test_foreign_space_selection_rejected_and_selected_scope_exact(self):
        other=self.a.post('/api/teams/organizations',json={'name':'Other'}).json()['space_id']
        self.assertEqual(self.a.post(f'/api/teams/organizations/{self.org}/backups/export',json={'password':SECRET,'space_ids':[other]}).status_code,404)
        second=self.a.post(f'/api/teams/organizations/{self.org}/spaces',json={'name':'Second'}).json()['id']
        raw=self.export(spaces=[second]);r=self.preview(raw);self.assertEqual(len(r.json()['spaces']),1);self.assertEqual(r.json()['spaces'][0]['id'],second)

    def test_preview_cross_account_expiry_cancel_and_quota(self):
        raw=self.export();tokens=[self.preview(raw).json()['preview_id'] for _ in range(3)]
        self.assertEqual(self.preview(raw).status_code,409)
        self.assertEqual(self.restore(tokens[0],self.e).status_code,404)
        self.e.delete('/api/teams/backups/previews/'+tokens[0]);self.assertEqual(self.restore(tokens[0]).status_code,200)
        self.a.delete('/api/teams/backups/previews/'+tokens[1]);self.assertEqual(self.restore(tokens[1]).status_code,404)
        with patch.object(backup.time,'time',return_value=time.time()+1000):self.assertEqual(self.restore(tokens[2]).status_code,410)

    def test_restore_confirmation_and_password_required(self):
        token=self.preview(self.export()).json()['preview_id']
        self.assertEqual(self.restore(token,confirmed=False).status_code,422)
        self.assertEqual(self.restore(token,password='incorrect-secret').status_code,422)

    def test_export_size_and_corrupt_source_attachment_blocked(self):
        with account_scope(self.ids[0]):teams.save_document(self.space,'file','text',file=('x.txt',b'abc'))
        with teams.transaction() as db:db.execute('UPDATE files SET content=?',(b'x',))
        self.assertEqual(self.a.post(f'/api/teams/organizations/{self.org}/backups/export',json={'password':SECRET}).status_code,409)
        self.assertFalse(self.a.get(f'/api/teams/organizations/{self.org}/diagnostics').json()['integrity']['healthy'])

    def test_diagnostics_are_scoped_and_never_include_content_or_queries(self):
        self.publish(body='HIDDEN-PRIVATE-TEXT');self.a.get(f'/api/teams/spaces/{self.space}/search?q=SECRETQUERY')
        r=self.a.get(f'/api/teams/organizations/{self.org}/diagnostics');self.assertEqual(r.status_code,200)
        self.assertNotIn('HIDDEN-PRIVATE-TEXT',r.text);self.assertNotIn('SECRETQUERY',r.text)
        self.assertTrue(r.json()['requests']['samples']>=2)
        with zipfile.ZipFile(io.BytesIO(self.a.get(f'/api/teams/organizations/{self.org}/diagnostics/export').content)) as z:self.assertIn('team-diagnostics.json',z.namelist())

    def test_percentiles_and_4xx_are_separate_from_service_failures(self):
        with account_scope(self.ids[0]):
            empty=ops.snapshot(self.org);self.assertIsNone(empty['requests']['p95_ms'])
            for i in range(1,21):ops.record(self.org,'/api/teams/spaces/{space}/search','GET',500 if i==20 else 403 if i==19 else 200,i,'synthetic')
            result=ops.snapshot(self.org)['requests']
        self.assertEqual((result['p50_ms'],result['p95_ms'],result['server_errors'],result['client_errors']),(10,19,1,1))

    def test_telemetry_failure_does_not_fail_business_request(self):
        with patch.object(ops,'record',side_effect=sqlite3.OperationalError('locked')):self.publish()

    def test_missing_index_detected(self):
        doc=self.publish()
        with teams.transaction() as db:db.execute('DELETE FROM document_search WHERE id=?',(doc['id'],))
        r=self.a.get(f'/api/teams/organizations/{self.org}/diagnostics').json();self.assertEqual(r['integrity']['index_missing'],1)

    def test_backup_http_body_limit_and_busy_guard(self):
        with patch.object(ops,'MAX_UPLOAD',100):
            self.assertEqual(self.preview(b'x'*101).status_code,413)
        with ops._lock:ops._accounts.add(self.ids[0])
        try:self.assertEqual(self.preview(b'x').status_code,409)
        finally:
            with ops._lock:ops._accounts.discard(self.ids[0])

    def test_future_schema_refused_without_downgrading(self):
        with closing(sqlite3.connect(self.root/'teams.sqlite3')) as db:db.execute('PRAGMA user_version=99')
        with self.assertRaises(RuntimeError):
            with teams.transaction():pass
        with closing(sqlite3.connect(self.root/'teams.sqlite3')) as db:self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],99)

    def test_local_doctor_is_read_only_and_detects_structure_damage(self):
        from scripts.team_doctor import inspect
        path=self.root/'teams.sqlite3';before=path.read_bytes()
        self.assertTrue(inspect(self.root)['healthy']);self.assertEqual(before,path.read_bytes())
        self.publish()
        with teams.transaction() as db:db.execute('DELETE FROM document_search')
        self.assertFalse(inspect(self.root)['healthy'])
        absent=self.root/'absent';self.assertFalse(inspect(absent)['healthy']);self.assertFalse(absent.exists())

    def test_corrupt_telemetry_is_reported_without_losing_core_diagnostics(self):
        (self.root/'team-observations.sqlite3').write_bytes(b'not-a-database')
        r=self.a.get(f'/api/teams/organizations/{self.org}/diagnostics')
        self.assertEqual(r.status_code,200);self.assertFalse(r.json()['requests']['available']);self.assertTrue(r.json()['integrity']['healthy'])

    def test_telemetry_does_not_mix_other_organizations(self):
        other=self.a.post('/api/teams/organizations',json={'name':'Other'}).json()['id']
        with account_scope(self.ids[0]):
            ops.record(other,'/api/teams/other','GET',500,9999,'private-trace')
            result=ops.snapshot(self.org)
        self.assertEqual(result['requests']['samples'],0);self.assertNotIn('private-trace',json.dumps(result))

    def test_chunked_upload_body_limit(self):
        raw=b'--test\r\nContent-Disposition: form-data; name="file"; filename="test.zip"\r\nContent-Type: application/zip\r\n\r\n'+b'x'*300+b'\r\n--test--\r\n'
        with patch.object(ops,'MAX_UPLOAD',100):
            r=self.a.post('/api/teams/backups/preview',headers={'Content-Type':'multipart/form-data; boundary=test'},content=iter([raw[:90],raw[90:]]))
        self.assertEqual(r.status_code,413)


if __name__=='__main__':unittest.main()

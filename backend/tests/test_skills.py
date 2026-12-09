"""Local Skill package round trips and invalid imports, with isolated storage."""
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend import skills
from backend.main import app


def archive(files):
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w') as z:
        for name,data in files.items(): z.writestr(name,data)
    return output.getvalue()


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.base=Path(self.temp.name)
        self.env=patch.dict(os.environ,{'PM_SKILLS_DIR':str(self.base/'skills')}); self.env.start()
    def tearDown(self):
        self.env.stop(); self.temp.cleanup()

    def test_zip_roundtrip_and_frozen_snapshot(self):
        files={'demo/SKILL.md':b'# Demo','demo/scripts/main.py':b'print(123)'}
        skills.install('demo',skills.unzip(archive(files)))
        frozen=skills.snapshot('demo',self.base/'snapshot')
        skills.install('demo',{'SKILL.md':b'# Changed'},replace=True)
        self.assertEqual(skills.digest(skills.files_at(self.base/'snapshot')),frozen['revision'])
        self.assertNotEqual(skills.get('demo')['revision'],frozen['revision'])
        skills.delete('demo'); self.assertEqual(skills.list_skills(),[])
        self.assertTrue((self.base/'snapshot'/'scripts'/'main.py').is_file())

    @unittest.skipUnless(os.name == 'nt', 'Windows sharing violations only')
    def test_transient_snapshot_lock_keeps_frozen_files(self):
        skills.install('demo', {'SKILL.md': b'# Demo', 'scripts/main.py': b'print(123)'})
        original = Path.rename
        blocked = False
        def rename(source, destination):
            nonlocal blocked
            if source.name == 'new' and not blocked:
                blocked = True
                error = PermissionError('synthetic sharing violation'); error.winerror = 32
                raise error
            return original(source, destination)
        with patch.object(Path, 'rename', rename):
            snapshot = skills.snapshot('demo', self.base/'snapshot')
        self.assertTrue(blocked)
        self.assertEqual(skills.digest(skills.files_at(self.base/'snapshot')), snapshot['revision'])
        self.assertEqual((self.base/'snapshot'/'scripts'/'main.py').read_bytes(), b'print(123)')

    @unittest.skipUnless(os.name == 'nt', 'Windows sharing violations only')
    def test_persistent_install_lock_rolls_back_existing_package(self):
        skills.install('demo', {'SKILL.md': b'# Original'})
        original = Path.rename
        def rename(source, destination):
            if source.name == 'demo' and source.parent.name.startswith('.skill-stage-'):
                error = PermissionError('synthetic sharing violation'); error.winerror = 32
                raise error
            return original(source, destination)
        with patch.object(Path, 'rename', rename), self.assertRaises(PermissionError):
            skills.install('demo', {'SKILL.md': b'# Changed'}, replace=True)
        self.assertEqual(skills.get('demo')['instructions'], '# Original')

    def test_invalid_import_preserves_existing_files(self):
        skills.install('demo',{'SKILL.md':b'valid'})
        for relative in ('../outside','/outside','C:/outside','scripts/CON.py','NUL','x.','x ', 'x/../../escape'):
            with self.subTest(relative=relative),self.assertRaises(ValueError):
                skills.install('demo',{'SKILL.md':b'bad',relative:b'bad'},replace=True)
        self.assertEqual(skills.get('demo')['instructions'],'valid')
        with self.assertRaises(ValueError): skills.install('two',{'SKILL.md':b'x','A.py':b'x','a.py':b'y'})
        with self.assertRaises(ValueError): skills.install('big',{'SKILL.md':b'x','script.py':b'x'*(skills.MAX_FILE+1)})
        with self.assertRaises(ValueError): skills.install('missing',{'README.md':b'x'})

    def test_zip_rejects_traversal_multiple_skills_and_links(self):
        for files in ({'demo/SKILL.md':b'x','demo/../bad':b'x'},
                      {'a/SKILL.md':b'x','b/SKILL.md':b'x'}, {'a/SKILL.md':b'x','other.txt':b'x'}):
            with self.assertRaises(ValueError): skills.unzip(archive(files))
        raw=io.BytesIO()
        with zipfile.ZipFile(raw,'w') as z:
            z.writestr('demo/SKILL.md','x'); info=zipfile.ZipInfo('demo/link');info.external_attr=0o120777<<16
            z.writestr(info,'outside')
        with self.assertRaises(ValueError): skills.unzip(raw.getvalue())

    def test_disabled_and_parent_link_are_rejected(self):
        skills.install('off',{'SKILL.md':b'x','.disabled':b''})
        self.assertFalse(skills.get('off')['enabled'])
        with self.assertRaises(ValueError): skills.snapshot('off',self.base/'snapshot')
        target=self.base/'target';target.mkdir();link=self.base/'link'
        try: link.symlink_to(target,target_is_directory=True)
        except OSError: self.skipTest('Windows user cannot create symlinks')
        with self.assertRaises(ValueError): skills.safe_path(link/'child','SKILL.md')

    def test_replaced_snapshot_removes_stale_files(self):
        skills.install('demo',{'SKILL.md':b'# first','old.py':b'print(123)'})
        destination=self.base/'snapshot';skills.snapshot('demo',destination)
        skills.install('demo',{'SKILL.md':b'# second','new.py':b'print(456)'},replace=True)
        result=skills.snapshot('demo',destination)
        self.assertFalse((destination/'old.py').exists())
        self.assertEqual(skills.digest(skills.files_at(destination)),result['revision'])

    def test_data_override_does_not_move_project_skills(self):
        with patch.dict(os.environ,{'PM_DATA_DIR':str(self.base/'data')}):
            override=os.environ.pop('PM_SKILLS_DIR')
            try:
                self.assertEqual(skills.root(),Path(skills.__file__).resolve().parents[1]/'.PsnMory'/'skills')
            finally:os.environ['PM_SKILLS_DIR']=override


class EndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); root=Path(self.temp.name)
        self.patches=[patch('backend.runtime_paths.ROOT_DATA_DIR',root),patch('backend.accounts.ROOT_DATA_DIR',root),
            patch.dict(os.environ,{'PM_SKILLS_DIR':str(root/'skills')}),patch.object(app.state,'allow_legacy_test_access',False)]
        for p in self.patches:p.start()
        self.client=TestClient(app);self.client.__enter__()
    def tearDown(self):
        self.client.__exit__(None,None,None)
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def register(self,name):
        self.assertEqual(self.client.post('/api/auth/register',json={'username':name,'password':'synthetic-password'}).status_code,200)

    def test_auth_edit_disable_export_and_shared_definition(self):
        self.assertEqual(self.client.get('/api/skills').status_code,401)
        self.register('SkillsAlice')
        self.assertEqual(self.client.put('/api/skills/demo',json={'instructions':'# Test'}).status_code,200)
        self.assertEqual(self.client.put('/api/skills/demo/file',json={'path':'scripts/run.py','content':'print(123)'}).status_code,200)
        self.assertEqual(self.client.get('/api/skills/demo/file',params={'path':'scripts/run.py'}).json()['content'],'print(123)')
        self.assertEqual(self.client.put('/api/skills/demo',json={'instructions':'# Changed','enabled':False}).status_code,200)
        self.assertEqual(self.client.get('/api/skills/demo/download').headers['content-type'],'application/zip')
        self.register('SkillsBob');self.assertFalse(self.client.get('/api/skills/demo').json()['enabled'])
        self.assertEqual(self.client.put('/api/skills/demo',json={'instructions':'x'},headers={'Origin':'https://evil.invalid'}).status_code,403)
        self.assertEqual(self.client.delete('/api/skills/demo').status_code,200)

    def test_folder_import_and_zip_roundtrip(self):
        self.register('SkillsImport')
        response=self.client.post('/api/skills/import-folder',data={'name':'folder'},files=[
            ('files',('demo/SKILL.md',b'# Demo','text/plain')),('files',('demo/scripts/run.py',b'print(123)','text/plain'))])
        self.assertEqual(response.status_code,200,response.text)
        raw=self.client.get('/api/skills/folder/download').content
        self.assertEqual(self.client.post('/api/skills/import',data={'name':'copy'},files={'file':('copy.zip',raw,'application/zip')}).status_code,200)
        self.assertEqual(self.client.post('/api/skills/import',data={'name':'copy'},files={'file':('copy.zip',raw,'application/zip')}).status_code,422)
        self.assertEqual(self.client.put('/api/skills/folder/file',json={'path':'../escape','content':'bad'}).status_code,422)

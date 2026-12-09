"""Material links resolve only authenticated, account-local attachment files."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

from fastapi.testclient import TestClient
from backend.main import app


class AttachmentResolutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patches = [patch('backend.runtime_paths.ROOT_DATA_DIR', root),
                        patch('backend.accounts.ROOT_DATA_DIR', root),
                        patch.object(app.state, 'allow_legacy_test_access', False)]
        for item in self.patches:
            item.start()
        self.client = TestClient(app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def register(self, name='TableAlice'):
        response = self.client.post('/api/auth/register', json={'username': name, 'password': 'table-qa-password'})
        self.assertEqual(response.status_code, 200, response.text)

    def upload(self, name='雷达 图像（原版）.pdf'):
        response = self.client.post('/api/attachments/upload', files={'file': (name, b'%PDF-synthetic-qa', 'application/pdf')})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_resolve_and_download_preserve_original_filename_and_bytes(self):
        self.register()
        upload = self.upload()
        file_id = upload['file_id']
        resolved = self.client.post('/api/attachments/resolve', json={'file_ids': [file_id, file_id, '0123456789abcdef']})
        self.assertEqual(resolved.status_code, 200)
        self.assertEqual(resolved.json(), {'files': {file_id: {'filename': upload['filename']}}})
        download = self.client.get('/api/attachments/' + file_id)
        self.assertEqual(download.content, b'%PDF-synthetic-qa')
        self.assertTrue(download.headers['content-disposition'].startswith('attachment;'))
        self.assertIn(upload['filename'], unquote(download.headers['content-disposition']))

    def test_other_account_cannot_resolve_or_download(self):
        self.register()
        file_id = self.upload()['file_id']
        self.register('TableBob')
        response = self.client.post('/api/attachments/resolve', json={'file_ids': [file_id]})
        self.assertEqual(response.json(), {'files': {}})
        self.assertEqual(self.client.get('/api/attachments/' + file_id).status_code, 404)

    def test_unauthenticated_requests_rejected(self):
        self.assertEqual(self.client.post('/api/attachments/resolve', json={'file_ids': []}).status_code, 401)

    def test_invalid_ids_and_batch_limit(self):
        self.register()
        response = self.client.post('/api/attachments/resolve', json={'file_ids': ['../accounts.json', '<script>', 'a' * 1000]})
        self.assertEqual(response.json(), {'files': {}})
        self.assertEqual(self.client.post('/api/attachments/resolve', json={'file_ids': ['a' * 16] * 101}).status_code, 422)

    def test_legacy_filename_fallback_and_deleted_file_unavailable(self):
        from backend.runtime_paths import account_scope
        from backend.api.attachments import ATTACH_DIR, find_file
        self.register()
        upload = self.upload()
        account_id = self.client.get('/api/auth/session').json()['account']['id']
        with account_scope(account_id):
            (ATTACH_DIR / '.names' / (upload['file_id'] + '.json')).unlink()
            expected = find_file(upload['file_id']).name.split('_', 1)[1]
        resolved = self.client.post('/api/attachments/resolve', json={'file_ids': [upload['file_id']]})
        self.assertEqual(resolved.json()['files'][upload['file_id']]['filename'], expected)
        self.assertEqual(self.client.delete('/api/attachments/' + upload['file_id']).status_code, 200)
        self.assertEqual(self.client.post('/api/attachments/resolve', json={'file_ids': [upload['file_id']]}).json(), {'files': {}})


if __name__ == '__main__':
    unittest.main()

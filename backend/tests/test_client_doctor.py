import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import ssl
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from scripts.team_doctor import inspect_client


class ClientDoctorTests(unittest.TestCase):
    def test_invalid_addresses_do_not_connect(self):
        for url in ('http://localhost', 'https://u:p@localhost', 'https://localhost/path',
                    'https://localhost/?q=secret', 'https://localhost/#x', 'https://localhost:bad', 'https://[invalid'):
            with patch('http.client.HTTPSConnection', side_effect=AssertionError('connected')):
                self.assertFalse(inspect_client(url, None)['healthy'])

    @unittest.skipUnless(shutil.which('openssl'), 'OpenSSL not installed')
    def test_actual_https_certificate_anonymous_contract_and_no_system_trust_writes(self):
        from backend.team_server import certificate
        class Handler(BaseHTTPRequestHandler):
            anonymous = 401
            health = {'status': 'ok', 'version': 'synthetic-test'}
            def log_message(self, *args): pass
            def do_GET(self):
                self.send_response(200 if self.path == '/health' else self.anonymous)
                self.end_headers()
                self.wfile.write(json.dumps(self.health).encode())
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cert, key = certificate(root, '127.0.0.1')
            server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            thread = Thread(target=server.serve_forever, daemon=True); thread.start()
            try:
                url = f'https://127.0.0.1:{server.server_port}'
                before = {p.name: p.read_bytes() for p in root.iterdir()}
                with patch.dict(os.environ, {'SSLKEYLOGFILE': str(root / 'no-write.log')}):
                    result = inspect_client(url, cert)
                self.assertTrue(result['healthy'], result)
                self.assertFalse(result['physical_remote_verified'])
                self.assertEqual(result['target_kind'], 'loopback')
                self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir()})
                Handler.anonymous = 200
                self.assertFalse(inspect_client(url, cert)['healthy'])
                Handler.anonymous = 401
                Handler.health = {'status': 'ok'}
                self.assertFalse(inspect_client(url, cert)['healthy'])
                Handler.health = {'status': 'ok', 'version': 'synthetic-test'}
                self.assertTrue(inspect_client(url.replace('127.0.0.1', 'localhost'), cert)['healthy'])
                other_cert, _ = certificate(root / 'untrusted', '127.0.0.1')
                self.assertFalse(inspect_client(url, other_cert)['healthy'])
            finally:
                server.shutdown(); server.server_close(); thread.join(timeout=5)

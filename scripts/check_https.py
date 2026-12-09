"""Isolated loopback HTTPS/auth smoke check; no trust, firewall or real-data changes."""
import argparse
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler, HTTPSHandler, HTTPCookieProcessor, Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.team_doctor import inspect_client


def check(folder):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    url = f'https://127.0.0.1:{port}'
    cert, key = folder / 'tls/server.crt', folder / 'tls/server.key'
    env = {**os.environ, 'PM_DATA_DIR': str(folder / 'data'), 'PM_SKILLS_DIR': str(folder / 'skills'),
           'PM_APP_HOME': str(folder), 'LOCALAPPDATA': str(folder / 'local'),
           'PM_SERVER_MODE': '1', 'PM_SERVER_ORIGINS': url,
           'PM_TEAM_PREWARM': 'off', 'PYTHONIOENCODING': 'utf-8'}
    command = 'from pathlib import Path; from backend.team_server import certificate; import sys; certificate(Path(sys.argv[1]), "127.0.0.1")'
    with (folder / 'server.log').open('x', encoding='utf-8') as log:
        subprocess.run([sys.executable, '-c', command, str(folder / 'tls')], cwd=ROOT, env=env,
                       stdout=log, stderr=log, check=True, timeout=60)
        process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1',
            '--port', str(port), '--ssl-certfile', str(cert), '--ssl-keyfile', str(key), '--no-access-log'],
            cwd=ROOT, env=env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 45
            while True:
                result = inspect_client(url, cert)
                if result['healthy']: break
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError('Isolated HTTPS service failed; see server.log')
                time.sleep(.2)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_verify_locations(cafile=str(cert))
            cookies = CookieJar()
            opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context), HTTPCookieProcessor(cookies))
            # Public fixed credentials, scoped to a disposable local service.
            request = Request(url + '/api/auth/register', data=json.dumps({
                'username': 'Synthetic HTTPS client', 'password': 'synthetic-https-test-password'}).encode(),
                headers={'Content-Type': 'application/json', 'Origin': url})
            with opener.open(request, timeout=10) as response:
                assert response.status == 200
            with opener.open(url + '/api/teams', timeout=10) as response:
                assert response.status == 200
            assert list(cookies) and all(cookie.secure for cookie in cookies)
            result.update(authenticated_access_status=200, secure_cookie=True, read_only=False,
                          scope='loopback_https_auth_smoke',
                          synthetic_only=True, paid_calls=0,
                          limits='Real app HTTPS and authenticated/anonymous access on loopback; not a physical second computer, load or HA test.')
            return result
        finally:
            process.terminate()
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists(): parser.error('Use a new output file to preserve earlier evidence')
    (ROOT / 'build').mkdir(exist_ok=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Keep logs and synthetic runtime for diagnosis, and never reuse a data directory.
    folder = Path(tempfile.mkdtemp(prefix='https-check-', dir=ROOT / 'build'))
    result = {'healthy': False, 'runtime': str(folder), 'paid_calls': 0}
    try:
        result.update(check(folder))
    except Exception as error:
        result['error_type'] = type(error).__name__
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print('HTTPS check: ' + ('passed' if result['healthy'] else 'failed') + '; report: ' + str(args.output))
    return 0 if result['healthy'] else 1


if __name__ == '__main__': raise SystemExit(main())

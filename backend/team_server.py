"""Run an isolated HTTPS LAN service: python -m backend.team_server --lan-ip ..."""
import argparse
import hashlib
import ipaddress
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import ssl
import tempfile


def certificate(directory, ip, openssl=None):
    directory.mkdir(parents=True, exist_ok=True)
    cert, key = directory / 'server.crt', directory / 'server.key'
    if cert.exists() or key.exists():
        if not cert.is_file() or not key.is_file():
            raise ValueError('证书文件不完整，请检查证书目录；不会覆盖已有文件')
        return cert, key
    executable = openssl or shutil.which('openssl')
    if not executable:
        raise ValueError('首次启动需要 OpenSSL 生成证书，或通过 --cert 和 --key 指定现有证书')
    with tempfile.TemporaryDirectory(prefix='cert-', dir=directory) as temporary:
        folder = Path(temporary)
        configuration = folder/'openssl.cnf'
        configuration.write_text('[req]\ndistinguished_name=dn\n[dn]\n', encoding='ascii')
        result = subprocess.run([str(executable), 'req', '-x509', '-newkey', 'rsa:3072', '-nodes',
            '-config', str(configuration),
            '-keyout', str(folder/'server.key'), '-out', str(folder/'server.crt'), '-days', '90',
            '-subj', '/CN=PersonalMemory-LAN', '-addext', f'subjectAltName=IP:{ip},IP:127.0.0.1,DNS:localhost',
            '-addext', 'extendedKeyUsage=serverAuth'], capture_output=True, timeout=60)
        if result.returncode:
            raise ValueError('HTTPS 证书生成失败，请检查 OpenSSL 配置')
        (folder/'server.key').replace(key)
        (folder/'server.crt').replace(cert)
        if os.name == 'nt':
            who = subprocess.run(['whoami', '/user', '/fo', 'csv', '/nh'], capture_output=True)
            match = re.search(rb'S-1-\d+(?:-\d+)+', who.stdout)
            if who.returncode or not match:
                raise ValueError('无法识别证书所属用户')
            for path in (key, cert):
                check = subprocess.run(['icacls', str(path), '/inheritance:r', '/grant:r', '*'+match[0].decode('ascii')+':(F)'], capture_output=True)
                if check.returncode:
                    raise ValueError('无法保护证书文件权限')
        else:
            key.chmod(0o600)
    return cert, key


def main():
    parser = argparse.ArgumentParser(description='Personal Memory HTTPS LAN service')
    parser.add_argument('--lan-ip', required=True)
    parser.add_argument('--port', type=int, default=8443)
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--openssl')
    parser.add_argument('--cert', type=Path)
    parser.add_argument('--key', type=Path)
    parser.add_argument('--check',action='store_true',help='只读检查既有配置和证书，不启动服务或生成文件')
    args = parser.parse_args()
    ip = ipaddress.ip_address(args.lan_ip)
    if ip.version != 4 or not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        parser.error('--lan-ip 必须是当前电脑的局域网 IPv4 地址')
    if not 1024 <= args.port <= 65535:
        parser.error('--port 应在 1024～65535 之间')
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local/share') / 'PersonalMemoryTeam'
    root = (args.data_dir or base/'data').expanduser().resolve()
    source = Path(__file__).resolve().parent/'data'
    installed = Path(os.environ.get('LOCALAPPDATA') or Path.home())/'PersonalMemory'/'data'
    if any(root.is_relative_to(p.resolve()) or p.resolve().is_relative_to(root) for p in (source, installed)):
        parser.error('团队服务必须使用独立的数据目录，不能直接使用桌面版个人数据')
    os.environ.update(PM_SERVER_MODE='1', PM_DATA_DIR=str(root),
        PM_SERVER_ORIGINS=','.join(f'https://{host}:{args.port}' for host in (str(ip), '127.0.0.1', 'localhost')))
    if bool(args.cert) != bool(args.key):
        parser.error('--cert 与 --key 必须一起提供')
    try:
        cert, key = (args.cert.resolve(), args.key.resolve()) if args.cert else (
            (root.parent/'tls'/str(ip)/'server.crt',root.parent/'tls'/str(ip)/'server.key') if args.check else certificate(root.parent/'tls'/str(ip), ip, args.openssl))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        from .deployment_checks import certificate_check
        checked=certificate_check(cert,key,str(ip))
        from . import server_mode
        server_mode.validate_configuration()
        fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text('ascii'))).hexdigest()
    except (ValueError, OSError, ssl.SSLError) as exc:
        parser.error(str(exc))
    if args.check:
        from .deployment_checks import readiness
        status=readiness(root)
        print(json.dumps({'configuration_valid':True,'certificate':checked,'storage':status},ensure_ascii=False,indent=2),flush=True)
        if not status['ready']:raise SystemExit(1)
        return
    root.mkdir(parents=True, exist_ok=True)
    (root.parent/'service-info.json').write_text(json.dumps({
        'url': f'https://{ip}:{args.port}', 'certificate_sha256':fingerprint,
        'certificate':str(cert), 'data_directory':str(root), 'pid':os.getpid()}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'团队服务：https://{ip}:{args.port}\n证书 SHA256：{fingerprint}', flush=True)
    import uvicorn
    uvicorn.run('backend.main:app', host=str(ip), port=args.port, ssl_certfile=str(cert),
                ssl_keyfile=str(key), proxy_headers=False, access_log=False, workers=1,
                limit_concurrency=100, timeout_keep_alive=10)


if __name__ == '__main__':
    main()

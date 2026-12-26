"""Offline snapshots, run by the maintenance container without the app master key."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import pyzipper


def check_volume(directory, proof=Path('/run/secrets/volume_device')):
    # init.sh verifies the LUKS mapping on the host before recording this device.
    if not directory.is_dir() or directory.is_symlink() or str(directory.stat().st_dev) != proof.read_text().strip():
        raise RuntimeError('加密卷未挂载或设备变化，请在宿主机重新检查加密卷')


def validate_name(name):
    if not isinstance(name, str) or name.split('/')[0] not in ('data', 'skills', 'home'):
        raise ValueError('无效的备份目录')
    if any(x in ('', '.', '..') for x in name.split('/')) or any(c in name for c in '\\:\0'):
        raise ValueError('无效的备份路径')
    if name.casefold().startswith('data/plugin-packages/'):
        raise ValueError('备份不允许包含可执行插件缓存')
    return name


def transfer(source, target):
    digest = hashlib.sha256()
    while block := source.read(1024*1024):
        digest.update(block)
        target.write(block)
    return digest.hexdigest()


def check_database(path):
    with closing(sqlite3.connect(path)) as db:
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('数据库完整性检查失败')


def write_snapshot(source, output, key):
    if len(key) != 32:
        raise ValueError('备份密钥必须为 32 字节')
    if not (source/'data/accounts.json').is_file():
        raise ValueError('缺少账号数据，不生成空快照')
    manifest = {}
    with pyzipper.AESZipFile(output, 'x', compression=pyzipper.ZIP_DEFLATED,
                             compresslevel=1, encryption=pyzipper.WZ_AES) as z:
        z.setpassword(key)
        for folder in ('data', 'skills', 'home'):
            base = source/folder
            if not base.is_dir() or base.is_symlink():
                raise ValueError('缺少独立数据目录')
            for path in sorted(base.rglob('*')):
                if folder == 'data' and path.relative_to(base).parts[0].casefold() == 'plugin-packages':
                    continue
                if path.is_symlink():
                    raise ValueError('备份不允许符号链接')
                if path.is_dir():
                    continue
                if not path.is_file():
                    raise ValueError('备份只允许普通文件')
                name = validate_name(path.relative_to(source).as_posix())
                # Never revive logged-out browsers or revoked mobile credentials.
                if re.fullmatch(r'data/(?:(?:devices|sessions)\.sqlite3(?:-wal|-shm|-journal)?|local-session\.json)', name):
                    continue
                item = str(len(manifest))
                with path.open('rb') as src, z.open(item, 'w', force_zip64=True) as dst:
                    manifest[item] = [name, transfer(src, dst)]
        z.writestr('manifest', json.dumps(manifest).encode())
    return manifest


def restore(archive, dest, key, expected=None):
    if len(key) != 32 or dest.exists() or dest.is_symlink():
        raise ValueError('需要独立备份密钥和全新的恢复目录')
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        root = Path(temp)/'state'
        for folder in ('data', 'skills', 'home'):
            (root/folder).mkdir(parents=True)
        with pyzipper.AESZipFile(archive) as z:
            z.setpassword(key)
            infos = z.infolist()
            if not infos or any(i.wz_aes_strength != 3 or not i.flag_bits & 1 for i in infos):
                raise ValueError('拒绝未加密或降级的快照')
            manifest = json.loads(z.read('manifest'))
            if expected is not None and manifest != expected:
                raise ValueError('快照与源数据不一致')
            if (len(infos) != len(manifest)+1 or
                    set(z.namelist()) != set(manifest) | {'manifest'}):
                raise ValueError('快照条目不完整')
            for item, (name, digest) in manifest.items():
                path = root/validate_name(name)
                path.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as src, path.open('xb') as dst:
                    if transfer(src, dst) != digest:
                        raise ValueError('文件校验失败')
        accounts_file = root/'data/accounts.json'
        records = json.loads(accounts_file.read_text('utf-8'))
        if not records['accounts']:
            raise ValueError('恢复数据缺少账号')
        for path in (root/'data').rglob('*.sqlite3'):
            if path.is_file() and path.name in {
                'core.sqlite3', 'resources.sqlite3', 'tasks.sqlite3', 'teams.sqlite3',
                'ai-usage.sqlite3', 'feedback.sqlite3', 'documents.sqlite3', 'todo-alarms.sqlite3',
                'team-observations.sqlite3', 'team-vector-cache.sqlite3', 'embeddings.sqlite3',
            }:
                check_database(path)
        # Discard recovery codes before publishing the recovered tree. An older
        # snapshot must not re-enable a code consumed after its creation.
        for record in records['accounts']:
            if 'mfa' in record:
                record['mfa']['recovery'] = []
        accounts_file.write_text(json.dumps(records), encoding='utf-8')
        root.rename(dest)
    return len(manifest)


def backup(source, output, scratch, key, keep=7):
    if keep < 1:
        raise ValueError('至少保留一个快照')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    final = output/f'pm-{stamp}.zip'
    with tempfile.TemporaryDirectory(dir=output) as folder:
        pending = Path(folder)/'pending.zip'
        manifest = write_snapshot(source, pending, key)
        with tempfile.TemporaryDirectory(dir=scratch) as test:
            count = restore(pending, Path(test)/'verified', key, manifest)
        with pending.open('r+b') as stream:
            os.fsync(stream.fileno())
        pending.rename(final)
    previous = sorted(p for p in output.iterdir() if p.is_file() and not p.is_symlink()
                      and re.fullmatch(r'pm-\d{8}T\d{12}Z\.zip',p.name))
    for path in previous[:-keep]:
        if path != final:
            path.unlink()
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--restore', metavar='SNAPSHOT')
    args = parser.parse_args()
    os.umask(0o077)
    scratch, output = Path('/scratch'), Path('/archives')
    check_volume(scratch)
    key = Path('/run/secrets/backup_key').read_bytes()
    if args.restore:
        if not re.fullmatch(r'pm-\d{8}T\d{12}Z\.zip',args.restore):
            raise ValueError('请选择有效快照')
        count = restore(output/args.restore, scratch/'recovered', key)
    else:
        check_volume(Path('/snapshot'))
        count = backup(Path('/snapshot'), output, scratch, key)
    print(f'状态恢复校验通过，共 {count} 个文件')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        raise SystemExit(f'快照操作失败 ({type(exc).__name__})，请检查空间、挂载、账号数据和密钥') from None

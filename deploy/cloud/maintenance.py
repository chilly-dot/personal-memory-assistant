"""Ubuntu host only. Never format a disk, replace live state or print secrets."""
import argparse
import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VOLUME = Path('/srv/pm-private')
ARCHIVES = Path('/var/backups/personal-memory')
STATE = VOLUME/'state'
KEYS = VOLUME/'secrets'


def require_luks():
    if VOLUME.is_symlink() or not VOLUME.is_mount():
        raise SystemExit('需要先在 /srv/pm-private 挂载独立的 LUKS 加密卷')
    device = VOLUME.stat().st_dev
    uuid = Path(f'/sys/dev/block/{os.major(device)}:{os.minor(device)}/dm/uuid')
    if not uuid.is_file() or not uuid.read_text().startswith(('CRYPT-LUKS1-', 'CRYPT-LUKS2-')):
        raise SystemExit('仅支持直接挂载的 LUKS 映射，拒绝使用普通磁盘')
    for directory in (STATE, KEYS, VOLUME/'scratch', VOLUME/'snapshot', ARCHIVES):
        if directory.is_symlink() or (directory.exists() and
                (not directory.is_dir() or (directory != ARCHIVES and directory.stat().st_dev != device))):
            raise SystemExit('目录必须独立且位于指定卷上')
    return device


def compose(*args, capture=False):
    return subprocess.run(['docker','compose','--env-file','.env','-f','compose.yml',*args],
                          cwd=HERE, check=True, text=True, stdout=subprocess.PIPE if capture else None).stdout


def prepare(directory, uid):
    directory.mkdir(mode=0o700, exist_ok=True)
    os.chown(directory, uid, uid)
    directory.chmod(0o700)


def hashes(directory):
    result = {}
    for path in directory.rglob('*'):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise SystemExit('请先检查源目录中的链接或特殊文件')
        if path.is_file():
            with path.open('rb') as stream:
                result[path.relative_to(directory)] = hashlib.file_digest(stream, 'sha256').digest()
    return result


def copy_state(source, target):
    with tempfile.TemporaryDirectory(dir=VOLUME) as tmp:
        stage = Path(tmp)/'state'
        original = hashes(source)
        shutil.copytree(source, stage, symlinks=True)
        if hashes(stage) != original:
            raise SystemExit('迁移校验不一致，未替换现有数据')
        for item in [stage, *stage.rglob('*')]:
            os.chown(item,10001,10001,follow_symlinks=False)
        stage.rename(target)


def initialize(device, legacy):
    if not STATE.exists() and (HERE/'state').exists() and not legacy:
        raise SystemExit('检测到旧目录，停服后请显式指定 --migrate-from 旧版部署目录')
    if legacy:
        if STATE.exists() or legacy.is_symlink() or (legacy/'state').is_symlink():
            raise SystemExit('迁移目标必须不存在，来源不能为链接')
        if subprocess.check_output(['docker','ps','-q','--filter','label=com.docker.compose.project=personal-memory',
                                    '--filter','label=com.docker.compose.service=app']).strip():
            raise SystemExit('迁移前请先停止旧版 app')
        if not (legacy/'state/data/accounts.json').is_file():
            raise SystemExit('找不到旧账号，拒绝空迁移')
    prepare(KEYS, 0)
    for filename in ('master.key', 'backup.key'):
        key = KEYS/filename
        if key.is_symlink():
            raise SystemExit('密钥不能是链接')
        if not key.exists():
            if STATE.exists() or (filename == 'backup.key' and any(ARCHIVES.glob('pm-*.zip'))):
                raise SystemExit('原密钥缺失，请恢复原始密钥')
            material = ((legacy/'secrets/master.key').read_bytes() if legacy and filename=='master.key'
                        else os.urandom(32))
            if len(material) != 32:
                raise SystemExit('原密钥无效，迁移已停止')
            with key.open('xb') as out:
                out.write(material)
        if key.stat().st_size != 32 or (legacy and filename=='master.key' and
                                        key.read_bytes() != (legacy/'secrets/master.key').read_bytes()):
            raise SystemExit('密钥格式或迁移密钥不匹配')
        os.chown(key,10001,10001)
        key.chmod(0o400)
    if (KEYS/'master.key').read_bytes() == (KEYS/'backup.key').read_bytes():
        raise SystemExit('必须使用独立备份密钥')
    if legacy:
        copy_state(legacy/'state', STATE)
    if not STATE.exists():
        prepare(STATE,10001)
        for name in ('data','home','skills'):
            prepare(STATE/name,10001)
    for name in ('data','home','skills'):
        part = STATE/name
        if not part.is_dir() or part.is_symlink() or part.stat().st_dev != device:
            raise SystemExit('数据子目录缺失或位于其他卷，请检查挂载')
    for path in (ARCHIVES, VOLUME/'scratch', VOLUME/'snapshot'):
        prepare(path,10001)
    proof = KEYS/'volume-device'
    if proof.is_symlink():
        raise SystemExit('设备记录不能是链接')
    if not proof.exists() or proof.read_text(encoding='ascii') != str(device):
        with tempfile.NamedTemporaryFile(dir=KEYS, delete=False) as temp:
            temp.write(str(device).encode('ascii'))
        Path(temp.name).replace(proof)
    proof.chmod(0o444)


def scheduled():
    if not compose('ps','--status','running','-q','app',capture=True).strip():
        raise SystemExit('服务未运行，跳过备份，请检查服务状态')
    snapshot = VOLUME/'snapshot'
    if any(snapshot.iterdir()):
        raise SystemExit('上次暂存未清理，请检查加密卷')
    try:
        try:
            compose('stop','app')
            copy_state(STATE, snapshot)
        finally:
            compose('start','app')
        compose('run','--rm','--no-deps','-T','snapshot')
    finally:
        if snapshot.is_dir() and not snapshot.is_symlink():
            shutil.rmtree(snapshot)
            prepare(snapshot,10001)


def main():
    import fcntl
    if os.geteuid() != 0:
        raise SystemExit('请使用 sudo')
    parser = argparse.ArgumentParser()
    parser.add_argument('operation',choices=('init','backup','check'))
    parser.add_argument('--migrate-from',type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    with Path('/run/personal-memory-maintenance.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        device = require_luks()
        if args.operation == 'init':
            initialize(device,args.migrate_from)
        elif args.operation == 'backup':
            scheduled()
        else:
            print('LUKS volume OK')


if __name__ == '__main__':
    main()

"""Check the deployable archive itself, including a clean resume source build."""
import argparse
import copy
import hashlib
import json
import os
import stat
from pathlib import Path, PurePosixPath
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    'resume-app/src/data/resumeDataTemplate.ts',
    'resume-app/src/store/useResumeStore.ts',
    'resume-app/package.json', 'resume-app/package-lock.json',
    'resume-app/vite.config.ts', 'resume-app/tsconfig.app.json',
    'frontend/assets/resume-professional.css',
    'backend/requirements.txt', 'deploy/cloud/Dockerfile',
    'deploy/cloud/compose.yml', 'deploy/cloud/init.sh', 'deploy/cloud/Caddyfile', '.dockerignore',
}


def inspect_archive(archive):
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        missing = REQUIRED - names
        if missing:
            raise ValueError('Missing build sources: ' + ', '.join(sorted(missing)))
        for name in names:
            p = PurePosixPath(name)
            if p.is_absolute() or '..' in p.parts or '\\' in name:
                raise ValueError('Unsafe archive path')
            if any(v in p.parts for v in ('state', 'secrets', 'node_modules')):
                raise ValueError('Private/generated directory in archive: ' + name)
            if 'data' in p.parts and name != 'resume-app/src/data/resumeDataTemplate.ts':
                raise ValueError('Unexpected data directory in archive: ' + name)
            entry = z.getinfo(name)
            expected = 0o755 if p.suffix == '.sh' else 0o644
            if entry.create_system != 3 or stat.S_IMODE(entry.external_attr >> 16) != expected:
                raise ValueError('Invalid source permissions: ' + name)
        dockerfile = z.read('deploy/cloud/Dockerfile').decode('utf-8')
        permissions = dockerfile.index('RUN chmod -R a+rX /app')
        user = dockerfile.index('USER 10001:10001')
        if permissions >= user or 'COPY ' in dockerfile[permissions:user]:
            raise ValueError('Runtime source permissions must follow every COPY and precede USER')
        if z.testzip() is not None:
            raise ValueError('Damaged archive')
        return names


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', action='store_true')
    parser.add_argument('--dependencies', type=Path, default=ROOT / 'resume-app',
                        help='App directory containing dependencies installed from the same lockfile')
    args = parser.parse_args()
    archive = ROOT / 'dist/mobile/PersonalMemory-Cloud-0.2.2-source.zip'
    names = inspect_archive(archive)
    # Regression: a package with the original omission must fail before delivery.
    stage = Path(tempfile.mkdtemp(prefix='cloud-source-check-', dir=ROOT / 'build'))
    broken = stage / 'missing-template.zip'
    with zipfile.ZipFile(archive) as source, zipfile.ZipFile(broken, 'w') as target:
        for name in REQUIRED - {'resume-app/src/data/resumeDataTemplate.ts'}:
            target.writestr(name, source.read(name))
    try:
        inspect_archive(broken)
    except ValueError as error:
        assert 'resumeDataTemplate.ts' in str(error)
    else:
        raise AssertionError('Missing source regression was accepted')
    bad_mode = stage / 'unreadable-source.zip'
    with zipfile.ZipFile(archive) as source, zipfile.ZipFile(bad_mode, 'w') as target:
        for name in REQUIRED:
            entry = copy.copy(source.getinfo(name))
            if name == 'backend/requirements.txt':
                entry.external_attr = (stat.S_IFREG | 0o600) << 16
            target.writestr(entry, source.read(name))
    try:
        inspect_archive(bad_mode)
    except ValueError as error:
        assert 'Invalid source permissions: backend/requirements.txt' in str(error)
    else:
        raise AssertionError('Unreadable source regression was accepted')
    report = {'ok': True, 'archive_files': len(names), 'missing_template_rejected': True,
              'source_modes_verified': True, 'unreadable_source_rejected': True,
              'non_root_runtime_permissions_step_verified': True,
              'runtime_data_excluded': True, 'resume_source_build_passed': False,
              'linux_container_build_passed': False}
    if args.build:
        app = stage / 'resume-app'
        with zipfile.ZipFile(archive) as z:
            for name in names:
                if name.startswith('resume-app/') or name == 'frontend/assets/resume-professional.css':
                    destination = stage / name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(z.read(name))
        dependency_app = args.dependencies.resolve()
        assert dependency_app.is_relative_to(ROOT.resolve())
        dependencies = dependency_app / 'node_modules'
        assert dependencies.is_dir()
        assert (app / 'package-lock.json').read_bytes() == (dependency_app / 'package-lock.json').read_bytes()
        package = json.loads((app / 'package.json').read_text('utf-8'))
        lock = json.loads((app / 'package-lock.json').read_text('utf-8'))
        for name in {*package.get('dependencies', {}), *package.get('devDependencies', {})}:
            installed = json.loads((dependencies / name / 'package.json').read_text('utf-8'))
            assert installed['version'] == lock['packages']['node_modules/' + name]['version'], 'Stale installed dependency: ' + name
        if os.name == 'nt':
            subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J',
                            str(app / 'node_modules'), str(dependencies)], check=True, capture_output=True)
        else:
            (app / 'node_modules').symlink_to(dependencies, target_is_directory=True)
        # Force full type checking; do not reuse cached project success.
        node = 'node.exe' if os.name == 'nt' else 'node'
        subprocess.run([node, str(dependencies / 'vue-tsc/bin/vue-tsc.js'), '-b', '--force'], cwd=app, check=True)
        subprocess.run([node, str(dependencies / 'vite/bin/vite.js'), 'build'], cwd=app, check=True)
        assert (app / 'dist/index.html').is_file()
        report['resume_source_build_passed'] = True
        report['built_source_sha256'] = hashlib.sha256(archive.read_bytes()).hexdigest()
    (ROOT / 'build/cloud-source-check.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report))


if __name__ == '__main__':
    main()

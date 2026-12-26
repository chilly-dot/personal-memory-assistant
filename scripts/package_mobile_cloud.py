"""Build a reviewed-source deployment archive; never copy the development workspace wholesale."""
import argparse,hashlib,json,re,shutil,stat,subprocess,sys,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'dist/mobile';PUBLIC=ROOT/'deploy/cloud/public'
PATTERN=re.compile(rb'\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}|ASIA[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{35})\b')
# This is application source containing blank defaults, not user records.
SOURCE_DATA_FILES={'resume-app/src/data/resumeDataTemplate.ts'}

def include_source_path(relative):
    parts=relative.parts
    if parts[:3]==('deploy','cloud','public') and '.apk' in relative.name.lower() and relative.name not in {'PersonalMemory-Android-0.2.2.apk','PersonalMemory-Android-0.2.2.apk.sha256'}:return False
    if any(v in {'node_modules','__pycache__','tests','dist','build','.git','.gradle','state','secrets'} for v in parts):return False
    if 'data' in parts and relative.as_posix() not in SOURCE_DATA_FILES:return False
    if parts[:2] in {('frontend','resume'),('frontend','promo')}:return False
    if relative.name.startswith('.env') and relative.name!='.env.example':return False
    if relative.suffix.lower() in {'.pyc','.log','.sqlite','.sqlite3','.db','.pem','.key','.pfx','.p12','.jks','.keystore','.dpapi'}:return False
    if relative.name in {'settings.json','accounts.json','local-session.json','local.properties'}:return False
    return True

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--resume-build-app',type=Path,default=ROOT/'resume-app')
    args=parser.parse_args()
    subprocess.run([sys.executable,str(ROOT/'scripts/verify_mobile_delivery.py')],check=True,cwd=ROOT)
    report=json.loads((OUT/'PersonalMemory-Android-0.2.2-verification.json').read_text('utf-8'))
    PUBLIC.mkdir(parents=True,exist_ok=True)
    for name in ('PersonalMemory-Android-0.2.2.apk','PersonalMemory-Android-0.2.2.apk.sha256'):
        shutil.copy2(OUT/name,PUBLIC/name)
    paths=[]
    for folder in ('backend','frontend','resume-app','deploy/cloud'):
        for p in (ROOT/folder).rglob('*'):
            if not p.is_file():continue
            relative=p.relative_to(ROOT)
            if not include_source_path(relative):continue
            assert not p.is_symlink() and p.resolve().is_relative_to(ROOT.resolve())
            paths.append(p)
    paths += [ROOT/p for p in ('.dockerignore','scripts/open-cloud-workspace.ps1','docs/MOBILE_CLOUD.md')]
    paths=list(dict.fromkeys(paths));manifest={};findings=[]
    missing=SOURCE_DATA_FILES-{p.relative_to(ROOT).as_posix() for p in paths}
    if missing:raise RuntimeError('Required application source missing: '+','.join(sorted(missing)))
    target=OUT/'PersonalMemory-Cloud-0.2.2-source.zip'
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=5) as archive:
        for path in sorted(paths):
            name=path.relative_to(ROOT).as_posix();data=path.read_bytes()
            if path.suffix=='.sh':data=data.replace(b'\r\n',b'\n')
            # APK has already undergone decompressed-content auditing.
            if path.suffix!='.apk' and PATTERN.search(data):findings.append(name)
            # ZipFile.writestr(name, ...) defaults to 0600: root-owned Docker
            # COPY sources then become unreadable by the non-root runtime user.
            entry=zipfile.ZipInfo.from_file(path,arcname=name)
            entry.create_system=3
            mode=0o755 if path.suffix=='.sh' else 0o644
            entry.external_attr=(stat.S_IFREG|mode)<<16
            entry.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(entry,data)
            manifest[name]=hashlib.sha256(data).hexdigest()
    if findings:
        target.unlink(missing_ok=True)
        raise RuntimeError('Possible credential patterns in source files (values not printed): '+','.join(findings))
    # Validate exactly the archived sources, including shared frontend CSS.
    subprocess.run([sys.executable,str(ROOT/'scripts/check_cloud_source_package.py'),'--build','--dependencies',str(args.resume_build_app)],check=True,cwd=ROOT)
    digest=hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix('.zip.sha256').write_text(digest+'  '+target.name+'\n',encoding='ascii')
    shutil.copy2(ROOT/'docs/MOBILE_CLOUD.md',OUT/'安装与云端部署说明.md')
    report.update({'cloud_source_archive':target.name,'cloud_source_sha256':digest,'cloud_source_files':len(manifest),
        'source_credential_patterns_found':0,
        'cloud_archive_validation':json.loads((ROOT/'build/cloud-source-check.json').read_text('utf-8')),
        'server_deployed':False,'phone_connected':False,'pending':['Final cloud build and resource acceptance','Verify domain and HTTPS availability','iQOO installation and background permissions','Cross-network sync and migration acceptance']})
    (OUT/'PersonalMemory-Mobile-Cloud-0.2.2-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    (ROOT/'build/mobile-cloud-source-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='sync_data_metrics'},ensure_ascii=False))

if __name__=='__main__':main()

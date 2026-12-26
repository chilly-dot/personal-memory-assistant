"""Verify compiled APK metadata, signatures and package contents before handoff."""
import hashlib,json,re,subprocess,sys,zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
APK=ROOT/'dist/mobile/PersonalMemory-Android-0.2.2.apk'

def main():
    aapt=ROOT/'build/android-tools/sdk/build-tools/35.0.0/aapt.exe'
    badging=subprocess.check_output([str(aapt),'dump','badging',str(APK)]).decode('utf-8',errors='replace')
    manifest=subprocess.check_output([str(aapt),'dump','xmltree',str(APK),'AndroidManifest.xml']).decode('utf-8',errors='replace')
    assert "package: name='cn.personalmemory.mobile'" in badging and "versionName='0.2.2'" in badging
    assert "sdkVersion:'26'" in badging and "targetSdkVersion:'35'" in badging
    assert 'application-debuggable' not in badging
    assert re.search(r'android:usesCleartextTraffic[^\n]*0x0\s*$',manifest,re.M)
    assert re.search(r'android:allowBackup[^\n]*0x0\s*$',manifest,re.M)
    permissions=re.findall(r"uses-permission: name='([^']+)'",badging)
    expected={'android.permission.INTERNET','android.permission.ACCESS_NETWORK_STATE','android.permission.POST_NOTIFICATIONS','android.permission.RECEIVE_BOOT_COMPLETED','android.permission.SCHEDULE_EXACT_ALARM'}
    assert set(permissions)==expected,permissions
    pattern=re.compile(rb'\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}|ASIA[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{35})\b')
    with zipfile.ZipFile(APK) as z:
        for name in z.namelist():
            assert not name.lower().endswith(('.jks','.keystore','.dpapi','.sqlite','.sqlite3','.pem','.key'))
            assert Path(name).name not in {'accounts.json','settings.json','local-session.json'}
            payload=z.read(name)
            assert not pattern.search(payload),'Credential-like pattern in '+name
        assert z.read('assets/cloud-downloads.js')==(ROOT/'mobile/android/app/src/main/assets/cloud-downloads.js').read_bytes()
        dex=b''.join(z.read(n) for n in z.namelist() if n.endswith('.dex'))
        for required in (b'checkWorkspaceBinding',b'WorkspaceActivity',b'CaptureService',b'ReminderReceiver',b'CloudActivity',b'SyncJob',b'WorkspacePages',b'workspace_kinds'):
            assert required in dex,required
        assert b'addJavascriptInterface' not in dex
    digest=hashlib.sha256(APK.read_bytes()).hexdigest()
    assert APK.with_suffix('.apk.sha256').read_text('ascii').split()[0]==digest
    signature=APK.with_name('PersonalMemory-Android-0.2.2-signature.txt').read_text('utf-8')
    assert 'Verified using v2 scheme (APK Signature Scheme v2): true' in signature
    tests=0
    for p in (ROOT/'mobile/android/app/build/test-results/testReleaseUnitTest').glob('TEST-*.xml'):
        value=ET.parse(p).getroot();assert value.get('failures')=='0' and value.get('errors')=='0';tests+=int(value.get('tests','0'))
    assert tests>=16
    report={'ok':True,'apk':APK.name,'bytes':APK.stat().st_size,'sha256':digest,'application_id':'cn.personalmemory.mobile','version':'0.2.2',
            'min_android_api':26,'target_android_api':35,'release_signed':True,'debuggable':False,'cleartext_http_enabled':False,
            'android_unit_tests_passed':tests,'requested_permissions':permissions,'credential_patterns_found':0,'private_data_or_signing_material_shipped':False,
            'actual_android_phone_test':False,'actual_cloud_deployment_test':False}
    APK.with_name('PersonalMemory-Android-0.2.2-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':main()

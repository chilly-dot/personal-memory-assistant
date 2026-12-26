"""Local Android release signing. Private material stays in ignored build/ only."""
import hashlib,json,os,secrets,subprocess,sys
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.secret_protection import _crypt

def main():
    if os.name!='nt':raise SystemExit('This workstation signing helper requires Windows DPAPI')
    java=ROOT/'build/android-tools/corretto/jdk17.0.21_1'
    sdk=ROOT/'build/android-tools/sdk'
    gradle=ROOT/'build/android-tools/gradle-8.11.1/bin/gradle.bat'
    private=ROOT/'build/mobile-signing';private.mkdir(parents=True,exist_ok=True)
    keystore=private/'personal-memory-mobile.jks';sealed=private/'password.dpapi'
    if '--existing-key' in sys.argv and not keystore.exists():raise RuntimeError('Existing key required')
    if keystore.exists()!=sealed.exists():raise RuntimeError('Incomplete signing material; do not replace the existing key')
    password=_crypt(sealed.read_bytes(),True).decode() if sealed.exists() else secrets.token_urlsafe(48)
    env={**os.environ,'JAVA_HOME':str(java),'ANDROID_HOME':str(sdk),
         'GRADLE_USER_HOME':str(ROOT/'build/android-tools/gradle-home'),
         'ANDROID_USER_HOME':str(ROOT/'build/android-tools/user'),
         'PM_ANDROID_KEYSTORE':str(keystore),'PM_ANDROID_SIGNING_PASSWORD':password}
    if not keystore.exists():
        # Password is passed by inherited environment, never on argv or stdout.
        sealed.write_bytes(_crypt(password.encode()))
        subprocess.run([str(java/'bin/keytool.exe'),'-genkeypair','-noprompt','-keystore',str(keystore),
            '-storetype','JKS','-alias','personal-memory-mobile','-storepass:env','PM_ANDROID_SIGNING_PASSWORD',
            '-keypass:env','PM_ANDROID_SIGNING_PASSWORD','-keyalg','RSA','-keysize','3072',
            '-validity','10000','-dname','CN=PersonalMemory Android, O=PersonalMemory'],env=env,check=True,cwd=ROOT)
    subprocess.run([str(gradle),'-p',str(ROOT/'mobile/android'),':app:assembleRelease',':app:testReleaseUnitTest','--no-daemon','--console=plain',*(['--offline'] if '--offline' in sys.argv else [])],env=env,check=True,cwd=ROOT)
    source=ROOT/'mobile/android/app/build/outputs/apk/release/app-release.apk'
    out=ROOT/'dist/mobile';out.mkdir(parents=True,exist_ok=True)
    target=out/'PersonalMemory-Android-0.2.2.apk';shutil.copy2(source,target)
    signer=sdk/'build-tools/35.0.0/apksigner.bat'
    result=subprocess.run([str(signer),'verify','--verbose','--print-certs',str(target)],env=env,check=True,capture_output=True,text=True)
    (out/'PersonalMemory-Android-0.2.2-signature.txt').write_text(result.stdout,encoding='utf-8')
    digest=hashlib.sha256(target.read_bytes()).hexdigest()
    (out/(target.name+'.sha256')).write_text(digest+'  '+target.name+'\n',encoding='ascii')
    print(json.dumps({'ok':True,'apk':str(target),'bytes':target.stat().st_size,'sha256':digest,'private_signing_material_shipped':False,'model_api_credentials_shipped':False}))

if __name__=='__main__':main()

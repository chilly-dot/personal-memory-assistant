"""Windows current-user DPAPI protection for model keys at rest.

Existing plaintext is accepted; the next explicit settings save protects it.
This is not isolation from programs running as the same Windows user.
"""
import base64
import os

PREFIX = 'dpapi:v1:'
SECTIONS = ('llm', 'embedding', 'image_gen', 'vision')
CLOUD_PREFIX = 'aesgcm:v1:'

def _cloud_crypt(raw, decrypt=False):
    from pathlib import Path
    from Cryptodome.Cipher import AES
    key_path=os.environ.get('PM_SECRET_KEY_FILE','')
    if not key_path:raise RuntimeError('云端需配置独立主密钥文件 PM_SECRET_KEY_FILE')
    path=Path(key_path)
    if os.name!='nt' and path.stat().st_mode & 0o077:
        raise RuntimeError('云端主密钥文件不得向其他用户开放读取权限')
    key=path.read_bytes()
    if len(key)!=32:raise RuntimeError('云端主密钥必须为32字节')
    if decrypt:
        if len(raw)<32:raise ValueError('密文不完整')
        cipher=AES.new(key,AES.MODE_GCM,nonce=raw[:16])
        return cipher.decrypt_and_verify(raw[32:],raw[16:32])
    cipher=AES.new(key,AES.MODE_GCM)
    encrypted,tag=cipher.encrypt_and_digest(raw)
    return cipher.nonce+tag+encrypted


def _crypt(raw, decrypt=False):
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(raw)
    incoming = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    outgoing = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    # Both APIs accept DATA_BLOB*, optional description, entropy, reserved,
    # prompt, flags, DATA_BLOB*. UI_FORBIDDEN prevents background prompts.
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise RuntimeError('无法使用当前Windows账号保护或读取模型密钥，请重新填写密钥')
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        kernel.LocalFree(outgoing.data)


def transform(settings, *, decrypt=False):
    from copy import deepcopy
    value = deepcopy(settings)
    for section in SECTIONS:
        cfg = value.get(section)
        if not isinstance(cfg, dict):
            continue
        if not decrypt:
            cfg.pop('key_protection_error', None)
        key = cfg.get('api_key')
        if not isinstance(key, str) or not key:
            continue
        if decrypt and key.startswith(CLOUD_PREFIX):
            try:
                cfg['api_key']=_cloud_crypt(base64.b64decode(key[len(CLOUD_PREFIX):],validate=True),True).decode('utf-8')
            except (OSError,ValueError,UnicodeError,RuntimeError):
                cfg['api_key']='';cfg['key_protection_error']=True
        elif decrypt and key.startswith(PREFIX):
            try:
                if os.name != 'nt':
                    raise RuntimeError('Windows-only key')
                cfg['api_key'] = _crypt(base64.b64decode(key[len(PREFIX):], validate=True), True).decode('utf-8')
            except (ValueError, UnicodeError, RuntimeError):
                # Permit the settings screen to open and replace a damaged or
                # different-Windows-user key; do not rewrite its original file.
                cfg['api_key'] = ''
                cfg['key_protection_error'] = True
        elif not decrypt and os.getenv('PM_SECRET_KEY_FILE'):
            cfg['api_key']=CLOUD_PREFIX+base64.b64encode(_cloud_crypt(key.encode())).decode('ascii')
        elif not decrypt and os.name == 'nt':
            cfg['api_key'] = PREFIX + base64.b64encode(_crypt(key.encode())).decode('ascii')
        elif not decrypt and (os.getenv('PM_SECRET_KEY_FILE') or os.getenv('PM_SERVER_MODE')=='1'):
            cfg['api_key']=CLOUD_PREFIX+base64.b64encode(_cloud_crypt(key.encode())).decode('ascii')
    return value

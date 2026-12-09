"""Windows current-user DPAPI protection for model keys at rest.

Existing plaintext is accepted; the next explicit settings save protects it.
This is not isolation from programs running as the same Windows user.
"""
import base64
import os

PREFIX = 'dpapi:v1:'
SECTIONS = ('llm', 'embedding', 'image_gen', 'vision')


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
        if decrypt and key.startswith(PREFIX):
            try:
                if os.name != 'nt':
                    raise RuntimeError('Windows-only key')
                cfg['api_key'] = _crypt(base64.b64decode(key[len(PREFIX):], validate=True), True).decode('utf-8')
            except (ValueError, UnicodeError, RuntimeError):
                # Permit the settings screen to open and replace a damaged or
                # different-Windows-user key; do not rewrite its original file.
                cfg['api_key'] = ''
                cfg['key_protection_error'] = True
        elif not decrypt and os.name == 'nt':
            cfg['api_key'] = PREFIX + base64.b64encode(_crypt(key.encode())).decode('ascii')
    return value

"""Spawn native tools without inheriting PyInstaller's private DLL search path."""
from __future__ import annotations
import ctypes
import subprocess
import sys
import threading

_spawn_lock = threading.RLock()


def run_program(command, *, timeout=None, capture_output=False, check=False, input=None, **kwargs):
    if capture_output:
        if 'stdout' in kwargs or 'stderr' in kwargs:
            raise ValueError('capture_output conflicts with stdout/stderr')
        kwargs['stdout'] = kwargs['stderr'] = subprocess.PIPE
    if input is not None:
        kwargs['stdin'] = subprocess.PIPE
    if sys.platform == 'win32' and getattr(sys, 'frozen', False):
        # The child inherits SetDllDirectory, whereas its own native DLLs have
        # a different ABI. Restore Python's directory immediately after spawn.
        with _spawn_lock:
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.SetDllDirectoryW.argtypes = [ctypes.c_wchar_p]
            kernel.SetDllDirectoryW.restype = ctypes.c_bool
            if not kernel.SetDllDirectoryW(None):
                raise OSError(ctypes.get_last_error(), '无法初始化工具运行环境')
            try:
                process = subprocess.Popen(command, **kwargs)
            finally:
                kernel.SetDllDirectoryW(sys._MEIPASS)
    else:
        process = subprocess.Popen(command, **kwargs)
    with process:
        try:
            stdout, stderr = process.communicate(input, timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise
        result = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result

"""Desktop lifecycle shared by the native host and authenticated settings API."""
from __future__ import annotations

import subprocess
import sys
import json
from pathlib import Path

controller = None
exiting = False
RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_VALUE = 'PersonalMemory'


def initialize_daily_startup(home: Path):
    """One-time opt-in for daily reminders; later user changes remain respected."""
    if sys.platform!='win32' or not getattr(sys,'frozen',False):return
    marker=home/'daily-reminder-startup.json'
    if marker.exists():return
    set_startup(True)
    home.mkdir(parents=True,exist_ok=True)
    temporary=marker.with_suffix('.tmp')
    temporary.write_text(json.dumps({'version':1,'initialized':True}),encoding='utf-8')
    temporary.replace(marker)


def startup_settings():
    if sys.platform != 'win32' or controller is None:
        return {'available': False, 'enabled': False}
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            command, _ = winreg.QueryValueEx(key, RUN_VALUE)
    except FileNotFoundError:
        command = ''
    return {'available': True, 'enabled': bool(command)}


def set_startup(enabled: bool):
    if sys.platform != 'win32' or controller is None or not getattr(sys, 'frozen', False):
        raise ValueError('请在 Windows 安装版中设置开机自动运行')
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            command = subprocess.list2cmdline([str(Path(sys.executable).resolve()), '--autostart'])
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass
    return startup_settings()


def reserve_exit():
    """Atomically refuse new writes only after all existing work is idle."""
    global exiting
    from . import accounts
    with accounts.LOCK:
        labels = sorted({label for tasks in accounts._busy.values() for label in tasks.values()})
        if labels:
            return '请先等待任务完成或在软件中取消任务：' + '、'.join(labels)
        exiting = True
    return ''

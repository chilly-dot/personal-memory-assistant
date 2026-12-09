"""运行时数据目录。

源码开发沿用 backend/data；安装版使用用户自己的 LocalAppData，避免升级或
卸载程序时覆盖记忆与附件。测试可用 PM_DATA_DIR 指向临时目录。
"""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from threading import RLock
from collections.abc import MutableMapping
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("PM_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        local = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "PersonalMemory" / "data"
    return Path(__file__).resolve().parent / "data"


ROOT_DATA_DIR = data_dir()
account_id: ContextVar[str] = ContextVar('pm_account', default='')


@contextmanager
def account_scope(identity: str):
    token = account_id.set(identity)
    try:
        yield
    finally:
        account_id.reset(token)


class AccountPath(os.PathLike):
    """Resolve paths inside the request/task context, never a mutable global user."""
    def __init__(self, *parts):
        self.parts = parts

    def path(self):
        identity = account_id.get()
        root = ROOT_DATA_DIR / 'profiles' / identity if identity else ROOT_DATA_DIR
        return root.joinpath(*self.parts)

    def __fspath__(self):
        return str(self.path())

    def __str__(self):
        return str(self.path())

    def __truediv__(self, other):
        return self.path() / other

    def __getattr__(self, name):
        return getattr(self.path(), name)


class ScopedProxy:
    """Lazy per-account services; importing the app never opens legacy data."""
    def __init__(self, factory):
        object.__setattr__(self, '_factory', factory)
        object.__setattr__(self, '_instances', {})
        object.__setattr__(self, '_scope_lock', RLock())

    def instance(self):
        key = account_id.get()
        with self._scope_lock:
            if key not in self._instances:
                self._instances[key] = self._factory()
            return self._instances[key]

    def __getattr__(self, name):
        return getattr(self.instance(), name)

    def __setattr__(self, name, value):
        setattr(self.instance(), name, value)

    def __delattr__(self, name):
        delattr(self.instance(), name)


DATA_DIR = AccountPath()


class ScopedDict(MutableMapping):
    def __init__(self):
        self._store = ScopedProxy(dict)

    def __getitem__(self, key):
        return self._store.instance()[key]

    def __setitem__(self, key, value):
        self._store.instance()[key] = value

    def __delitem__(self, key):
        del self._store.instance()[key]

    def __iter__(self):
        return iter(self._store.instance())

    def __len__(self):
        return len(self._store.instance())

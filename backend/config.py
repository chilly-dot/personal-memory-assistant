"""全局配置：从 backend/data/settings.json 加载与保存。

特性：
- 启动时 load
- 提供 `maybe_reload()` 监测文件 mtime 变化，自动 reload
- 提供 `get_llm_cfg()` / `get_embed_cfg()`，每次调用先 maybe_reload 再返回
  （settings.json 文件改动后，下次调用立即生效，无需重启）
"""
from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from .runtime_paths import DATA_DIR
from .secret_protection import transform


from .runtime_paths import AccountPath
SETTINGS_PATH = AccountPath("settings.json")


def _defaults() -> dict[str, Any]:
    return {
        "llm": {
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "",
            "model": "deepseek-chat",
        },
        "embedding": {
            "base_url": "",
            "api_key": "",
            "model": "",
            "dimension": 0,
        },
        "image_gen": {
            "base_url": "",
            "api_key": "",
            "model": "",
        },
        "vision": {"base_url":"", "api_key":"", "model":"", "use_llm_credentials":False},
        "memory": {
            "short_capacity": 20,
            "promotion_threshold": 6,
            "importance_llm_judge": False,
            "auto_semantic": True,
        },
        "agent": {"max_steps": 200, "timeout_seconds": 1800},
    }


class Config:
    """运行时配置单例。"""

    def __init__(self) -> None:
        self._settings: dict[str, Any] = {}
        self._mtime: float = 0.0
        self.reload()

    def reload(self) -> None:
        """从磁盘读 settings.json。"""
        if SETTINGS_PATH.exists():
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                self._settings = transform(json.load(f), decrypt=True)
            try:
                self._mtime = SETTINGS_PATH.stat().st_mtime
            except OSError:
                self._mtime = 0.0
        else:
            self._settings = _defaults()
            self.save()
            self._mtime = 0.0

    def maybe_reload(self) -> None:
        """如果文件被外部修改（mtime 变），自动 reload。"""
        try:
            if SETTINGS_PATH.exists():
                mtime = SETTINGS_PATH.stat().st_mtime
                if mtime > self._mtime + 0.5:  # 0.5s 容差
                    self.reload()
        except OSError:
            pass

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        from .persistence.core_store import atomic_json
        atomic_json(SETTINGS_PATH, transform(self._settings))
        try:
            self._mtime = SETTINGS_PATH.stat().st_mtime
        except OSError:
            self._mtime = 0.0

    def update(self, patch: dict[str, Any]) -> None:
        """深合并更新配置。"""
        self.maybe_reload()
        previous = deepcopy(self._settings)
        try:
            self._deep_merge(self._settings, patch)
            self.save()
        except BaseException:
            self._settings = previous
            raise

    # ---------- 便捷访问 ----------
    @property
    def settings(self) -> dict[str, Any]:
        """访问时自动 maybe_reload。"""
        self.maybe_reload()
        return self._settings

    def get_llm_cfg(self) -> dict[str, Any]:
        self.maybe_reload()
        return self._settings.get("llm", {}) or {}

    def get_embed_cfg(self) -> dict[str, Any]:
        self.maybe_reload()
        return self._settings.get("embedding", {}) or {}

    def get_image_gen_cfg(self) -> dict[str, Any]:
        self.maybe_reload()
        return self._settings.get("image_gen", {}) or {}

    def get_vision_cfg(self) -> dict[str, Any]:
        self.maybe_reload()
        value=dict(self._settings.get('vision',{}) or {})
        if value.get('use_llm_credentials'):
            llm=self.get_llm_cfg()
            value['base_url']=llm.get('base_url','')
            value['api_key']=llm.get('api_key','')
        return value

    @staticmethod
    def _deep_merge(base: dict, patch: dict) -> None:
        for k, v in patch.items():
            if k in base and isinstance(base[k], dict) and isinstance(v, dict):
                Config._deep_merge(base[k], v)
            else:
                base[k] = v


from .runtime_paths import ScopedProxy
config = ScopedProxy(Config)

"""记忆模块抽象基类：三类记忆统一接口。"""
from __future__ import annotations

from abc import ABC, abstractmethod

from .schema import MemoryItem


class MemoryBase(ABC):
    """所有记忆模块的抽象基类（working / episodic / semantic 各自继承）。"""

    memory_type: str = ""      # 子类必须覆盖
    default_tier: str = ""     # 子类必须覆盖

    @abstractmethod
    async def write(self, item: MemoryItem) -> MemoryItem:
        """写入并发出 SSE 事件。"""

    @abstractmethod
    async def read(self, query: str, top_k: int = 5) -> list[MemoryItem]:
        """检索（query 形式见各模块：working=最近 N 条，semantic=embedding）。"""

    @abstractmethod
    async def list_all(self) -> list[MemoryItem]:
        """全部列出（用于浏览视图）。"""

    @abstractmethod
    async def delete(self, item_id: str) -> bool:
        """删除一条。"""

    @abstractmethod
    async def clear(self) -> None:
        """清空。"""

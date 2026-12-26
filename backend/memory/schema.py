"""记忆条目 schema：引擎维度（memory_type × storage_tier）+ 个人档案领域字段。

引擎三档沿用原设计：
  - working/short  当前对话上下文（内存 FIFO）
  - episodic/mid   历史对话摘要（JSONL）
  - semantic/long  个人档案持久记忆（向量 + JSONL）——手动录入 / 聊天抽取 / 批量导入都落这里

领域字段（仅 semantic 档案条目有意义，其余类型留空）：
  - category    档案类别（info/honor/project/work/skill/preference/other）
  - tags        自由标签
  - event_time  事项发生时间（自由文本，如 "2024-06" / "大二下学期"）
  - attachments 附件列表（证书照片、项目文档等）
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


# 引擎类型枚举
MemoryType = Literal["working", "episodic", "semantic"]
StorageTier = Literal["short", "mid", "long"]

# 档案类别（semantic 条目的领域分类）
Category = str  # Stable IDs in the account-local category catalogue.
CATEGORIES = ["info", "honor", "project", "work", "skill", "preference", "other"]
MAX_ATTACHMENTS = 10

CATEGORY_ZH = {
    "info": "个人信息",
    "honor": "荣誉奖项",
    "project": "项目经历",
    "work": "工作经历",
    "skill": "技能证书",
    "preference": "偏好习惯",
    "other": "其他",
}


def now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def new_id() -> str:
    return uuid.uuid4().hex


class Attachment(BaseModel):
    """挂在记忆条目上的附件文件（实体文件存 data/attachments/）。"""

    file_id: str
    filename: str          # 展示名（含扩展名）
    path: str              # 相对 backend/data/ 的路径，如 attachments/2026-10/ab12_cert.jpg
    size: int = 0
    mime: str = ""


class MemoryItem(BaseModel):
    """统一的记忆条目。

    引擎维度：
      - memory_type:  working / episodic / semantic
      - storage_tier: short / mid / long
    领域维度（semantic 档案条目）：
      - category / tags / event_time / attachments
    """

    id: str = Field(default_factory=new_id)
    memory_type: MemoryType
    storage_tier: StorageTier
    text: str
    summary: Optional[str] = None
    metadata: dict = Field(default_factory=dict)

    model_config = ConfigDict(validate_assignment=True)  # setattr 赋值时重新校验（更新接口用 dict patch 字段）

    # ---- 个人档案领域字段 ----
    category: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    event_time: Optional[str] = None
    # Chat can retain an entire batch. Manual forms enforce their own limits.
    attachments: List[Attachment] = Field(default_factory=list)

    # ---- 引擎生命周期字段 ----
    created_at: int = Field(default_factory=now_ms)
    updated_at: int = Field(default_factory=now_ms)
    last_access_at: int = Field(default_factory=now_ms)
    access_count: int = 0
    importance: float = 0.5
    vector_id: Optional[int] = None  # 仅 long 类型有，npy 矩阵里的行索引
    source_id: Optional[str] = None

    def touch(self) -> None:
        """访问时更新 last_access_at 与 access_count。"""
        self.last_access_at = now_ms()
        self.access_count += 1

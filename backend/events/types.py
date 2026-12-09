"""事件类型枚举与前端颜色 / 档位样式映射。"""
from __future__ import annotations

from typing import Literal


# 事件 type 字段可选值
EventType = Literal[
    "write",            # 新增一条记忆
    "commit",           # 持久化写入完成
    "promote",          # 晋升（episodic→semantic 等）
    "summarize",        # working → episodic 摘要
    "retrieve",         # 检索召回
    "llm.generate",     # LLM 真正生成了回复
    "llm.skip",         # 程序记忆命中跳过 LLM
    "decay",            # 衰减执行
    "mode.switched",    # 系统/记忆模式切换
    "system.info",      # 系统消息（如连接 hello）
    "error",            # 错误事件
]


# 前端颜色映射（按 memory_type）
COLORS = {
    "working":    "#4A90E2",  # 蓝
    "episodic":   "#7ED321",  # 绿
    "semantic":   "#9013FE",  # 紫
    "procedural": "#F5A623",  # 橙
    "retrieve":   "#50E3C2",  # 青
    "system":     "#999999",  # 灰
}


# 档位视觉风格（前端用：短=实色/中=半透明/长=深色边框）
TIER_STYLE = {
    "short": "solid",
    "mid":   "translucent",
    "long":  "deep-border",
}

"""/api/memory/* 记忆 CRUD + 浏览 + 检索。

- /memory/entries ：档案条目浏览（按类别筛选 / 关键词过滤 / 排序）
- /memory/entry   ：手动录入与编辑（表单）
- /memory/episodes：情景记忆（对话摘要）列表
- /memory/search  ：语义检索
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..events.bus import bus
from ..memory import (
    episodic_memory,
    retriever,
    semantic_memory,
    working_memory,
)
from ..memory.schema import Attachment, MAX_ATTACHMENTS, MemoryItem,now_ms
from ..memory.semantic import award_features_compatible
from ..todo_memory import cleanup_unreferenced_files
from ..todos import todo_store, is_overdue
from .attachments import canonicalize_attachments


log = logging.getLogger(__name__)
router = APIRouter()


class CategoryName(BaseModel):
    name: str = Field(max_length=100)


class CategoryBatch(BaseModel):
    item_ids: list[str] = Field(min_length=1, max_length=10000)
    category: str


@router.get('/memory/categories')
async def list_categories():
    from ..memory.categories import catalogue
    return {'categories': catalogue()}


@router.post('/memory/categories', status_code=201)
async def create_category(req: CategoryName):
    from ..memory import categories
    from ..memory.knowledge import locks
    async with locks.instance():
        try:
            return categories.create(req.name)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None


@router.put('/memory/categories/{identity}')
async def rename_category(identity: str, req: CategoryName):
    from ..memory import categories
    from ..memory.knowledge import locks
    async with locks.instance():
        try:
            row = categories.rename(identity, req.name)
            from ..memory.retrieval_index import invalidate
            invalidate(semantic_memory)
            return row
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None


@router.delete('/memory/categories/{identity}')
async def delete_category(identity: str):
    from ..memory import categories
    from ..memory.knowledge import locks
    async with locks.instance():
        if identity == 'other' or not any(c['id'] == identity for c in categories.catalogue()):
            raise HTTPException(422, '该分类不能删除或已经不存在')
        ids = [it.id for it in await semantic_memory.list_all(include_archived=True) if it.category == identity]
        moved = await semantic_memory.reclassify(ids, 'other', remove_category=identity)
    return {'deleted': True, 'moved': moved}


@router.post('/memory/reclassify')
async def reclassify_entries(req: CategoryBatch):
    from ..memory.knowledge import locks
    async with locks.instance():
        try:
            current_ids = {it.id for it in await semantic_memory.list_all()}
            if not set(req.item_ids) <= current_ids:
                raise ValueError('部分记忆已删除或合并，请刷新后重新选择')
            return {'updated': await semantic_memory.reclassify(req.item_ids, req.category)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

_TYPE_MAP = {
    "working": working_memory,
    "episodic": episodic_memory,
    "semantic": semantic_memory,
}


# ----------------------------------------------------------------------------
# 浏览：档案条目
# ----------------------------------------------------------------------------
@router.get("/memory/entries")
async def list_entries(
    category: Optional[str] = None,
    q: Optional[str] = None,
    sort: str = "created",   # created | event_time | importance
):
    """档案条目列表（semantic/long），供记忆库浏览页。"""
    items = await semantic_memory.list_all()
    if category:
        items = [it for it in items if (it.category or "other") == category]
    if q:
        needle = q.lower().strip()
        items = [it for it in items if needle in (
            it.text + " " + (it.metadata.get("title") or "") + " "
            + (it.event_time or "") + " " + " ".join(it.tags)
        ).lower()]
    if sort == "event_time":
        items.sort(key=lambda it: (it.event_time or "", it.created_at), reverse=True)
    elif sort == "importance":
        items.sort(key=lambda it: -(it.importance or 0))
    else:
        items.sort(key=lambda it: -it.created_at)
    return [it.model_dump() for it in items]


@router.get("/memory/episodes")
async def list_episodes():
    """情景记忆（对话摘要）列表，时间倒序。"""
    items = await episodic_memory.list_all()
    items = sorted(items, key=lambda it: -it.created_at)
    return [it.model_dump() for it in items]


@router.get("/memory/stats")
async def memory_stats():
    """统计：各档案类别数量 + 各层总数（记忆库页头部）。"""
    semantic = await semantic_memory.list_all()
    by_category: dict[str, int] = {}
    for it in semantic:
        c = it.category or "other"
        by_category[c] = by_category.get(c, 0) + 1
    working = await working_memory.list_all()
    episodes = await episodic_memory.list_all()
    return {
        "archive_total": len(semantic),
        "by_category": by_category,
        "with_attachments": sum(1 for it in semantic if it.attachments),
        "working": len(working),
        "episodic": len(episodes),
    }


# ----------------------------------------------------------------------------
# 手动录入 / 编辑
# ----------------------------------------------------------------------------
class EntryRequest(BaseModel):
    category: str = "other"
    title: str = ""
    text: str
    event_time: Optional[str] = None
    tags: list[str] = []
    attachments: list[Attachment] = Field(default_factory=list, max_length=MAX_ATTACHMENTS)


@router.post("/memory/entry")
async def create_entry(req: EntryRequest):
    """手动录入一条档案记忆（semantic/long）。"""
    if not req.text.strip():
        raise HTTPException(400, "内容不能为空")
    from ..memory.categories import require
    try:
        category = require(req.category)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    try:
        attachments = canonicalize_attachments(req.attachments)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    item = MemoryItem(
        memory_type="semantic",
        storage_tier="long",
        text=req.text.strip(),
        category=category,
        tags=[t.strip() for t in req.tags if t.strip()][:8],
        event_time=(req.event_time or "").strip() or None,
        attachments=attachments,
        metadata={"title": req.title.strip(), "source": "manual"},
    )
    # Manual entry is explicitly asserted by the user, with an inspectable source.
    item.metadata.update(confidence=1.0,sources=[{'kind':'manual','source_id':item.id,
        'quote':item.text,'recorded_at':item.created_at,'confidence':1.0,'label':'手动录入'}])
    saved=await semantic_memory.write(item)
    return saved.model_dump()


class EntryPatch(BaseModel):
    category: Optional[str] = None
    title: Optional[str] = None
    text: Optional[str] = None
    event_time: Optional[str] = None
    tags: Optional[list[str]] = None
    attachments: Optional[list[Attachment]] = Field(default=None, max_length=MAX_ATTACHMENTS)
    confidence: float | None=Field(default=None,ge=0,le=1)
    sources: list[dict] | None=Field(default=None,max_length=1000)
    resolve_conflicts: bool=False
    expected_updated_at: int | None=None


@router.put("/memory/entry/{item_id}")
async def update_entry(item_id: str, req: EntryPatch):
    from ..memory.knowledge import locks
    async with locks.instance():
        return await _update_entry(item_id,req)


async def _update_entry(item_id: str, req: EntryPatch):
    from ..memory.knowledge import history
    item_id=semantic_memory.resolve_id(item_id)
    before=next((x for x in await semantic_memory.list_all() if x.id==item_id),None)
    if before is None: raise HTTPException(404,'item not found')
    if req.expected_updated_at is not None and req.expected_updated_at!=before.updated_at:
        raise HTTPException(409,'记忆已更新，请重新打开详情后核对来源')
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    if 'category' in patch:
        from ..memory.categories import require
        try:
            patch['category'] = require(patch['category'])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    resolve=patch.pop('resolve_conflicts',False)
    patch.pop('expected_updated_at',None)
    meta=dict(before.metadata)
    if 'confidence' in req.model_fields_set: meta['confidence']=req.confidence
    if 'confidence' in patch: meta['confidence']=patch.pop('confidence')
    if 'sources' in patch:
        from ..memory.knowledge import Source
        try: meta['sources']=[Source.model_validate(s).model_dump(mode='json') for s in patch.pop('sources')]
        except ValueError: raise HTTPException(422,'来源字段格式无效') from None
    if resolve:
        meta['conflicts']=[{**c,'status':'resolved','resolved_at':now_ms()} for c in meta.get('conflicts',[])]
    meta['history']=[*before.metadata.get('history',[]),history(before,'用户编辑或核对来源')]
    patch['metadata']=meta
    removed_attachments = []
    if "attachments" in patch:
        try:
            patch["attachments"] = [a.model_dump() for a in canonicalize_attachments(req.attachments or [])]
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        before = next((x for x in await semantic_memory.list_all() if x.id == item_id), None)
        if before:
            remaining = {a["file_id"] for a in patch["attachments"]}
            removed_attachments = [a for a in before.attachments if a.file_id not in remaining]
    if "title" in patch:
        # title 存 metadata
        item = next((x for x in await semantic_memory.list_all() if x.id == item_id), None)
        if item is None:
            raise HTTPException(404, "item not found")
        meta["title"] = (patch.pop("title") or "").strip()
        patch["metadata"] = meta
    try: it = await semantic_memory.update(item_id, patch)
    except ValueError as exc: raise HTTPException(409,str(exc)) from None
    if it is None:
        raise HTTPException(404, "item not found")
    await cleanup_unreferenced_files(removed_attachments)
    return it.model_dump()


# ----------------------------------------------------------------------------
# 通用删除 / 清空 / 重置
# ----------------------------------------------------------------------------
@router.delete("/memory/{mem_type}/{tier}/{item_id}")
async def delete_item(mem_type: str, tier: str, item_id: str):
    if mem_type not in _TYPE_MAP:
        raise HTTPException(400, f"invalid memory type: {mem_type}")
    attachments = []
    if mem_type == "semantic":
        item_id=semantic_memory.resolve_id(item_id)
        before = next((x for x in await semantic_memory.list_all() if x.id == item_id), None)
        attachments = list(before.attachments) if before else []
    ok = await _TYPE_MAP[mem_type].delete(item_id)
    if not ok:
        raise HTTPException(404, "item not found")
    await cleanup_unreferenced_files(attachments)
    await bus.publish({
        "type": "write",
        "memory_type": mem_type,
        "storage_tier": tier,
        "summary": f"deleted {mem_type}/{tier}/{item_id[:6]}",
        "data": {"id": item_id},
    })
    return {"deleted": True}


@router.post("/memory/clear")
async def clear(mem_type: Optional[str] = None):
    targets = [mem_type] if mem_type else list(_TYPE_MAP.keys())
    for t in targets:
        if t in _TYPE_MAP:
            await _TYPE_MAP[t].clear()
    return {"cleared": targets}


@router.post("/memory/reset")
async def reset_all():
    """一键重置：清空三类记忆 + 向量索引（不可恢复）。"""
    from ..persistence.vector_store import vector_store
    for t in _TYPE_MAP:
        await _TYPE_MAP[t].clear()
    vector_store.clear()
    await bus.publish({
        "type": "reset",
        "memory_type": None,
        "storage_tier": None,
        "summary": "全部记忆已重置（3 类 + 向量索引）",
        "data": {},
    })
    return {"reset": True}


# ----------------------------------------------------------------------------
# 检索
# ----------------------------------------------------------------------------
class SearchRequest(BaseModel):
    query: str
    top_k: int = 5


# ----------------------------------------------------------------------------
# 统计聚合（📊 统计视图数据源）
# ----------------------------------------------------------------------------
from collections import Counter
from datetime import datetime as _dt2

@router.get("/stats")
async def memory_stats_full():
    """统计页数据：总量/类别分布/每日增长/访问热度/待办状态。"""
    from collections import Counter as _C
    semantic = await semantic_memory.list_all()
    episodes = await episodic_memory.list_all()
    working = await working_memory.list_all()
    todos = todo_store.list("all")

    by_cat = _C((it.category or "other") for it in semantic)
    by_day = _C(_dt2.fromtimestamp(it.created_at / 1000).strftime("%Y-%m-%d")
                for it in semantic)
    days = sorted(by_day)
    growth = [{"date": d, "count": sum(v for dd, v in by_day.items() if dd <= d)} for d in days]
    top_accessed = sorted(semantic, key=lambda it: -(it.access_count or 0))[:8]
    return {
        "totals": {
            "semantic": len(semantic), "episodic": len(episodes), "working": len(working),
            "attachments": sum(len(it.attachments or []) for it in semantic),
        },
        "by_category": dict(by_cat),
        "growth": growth,
        "top_accessed": [{"title": (it.metadata or {}).get("title") or (it.text or "")[:24],
                          "category": it.category, "count": it.access_count or 0}
                         for it in top_accessed],
        "todos": {"total": len(todos),
                  "pending": sum(1 for t in todos if t.status == "pending"),
                  "completed": sum(1 for t in todos if t.status == "completed"),
                  "overdue": sum(is_overdue(t) for t in todos)},
    }


@router.post("/memory/search")
async def search(req: SearchRequest):
    """档案语义检索（embedding；未配置时自动退化为关键词）。"""
    hits = await semantic_memory.read(req.query, top_k=req.top_k)
    return [it.model_dump() for it in hits]


@router.get('/memory/retrieval-status')
async def retrieval_status():
    return semantic_memory.retrieval_status()


class ReindexRequest(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)


@router.post('/memory/reindex')
async def reindex_memory(req: ReindexRequest):
    from contextlib import nullcontext
    from uuid import uuid4
    from ..ai_governance import CURRENT, task_scope
    # Keep an existing task's budget; a standalone HTTP batch receives its own.
    scope = nullcontext() if CURRENT.get() else task_scope({'id': 'reindex-' + uuid4().hex})
    try:
        with scope:
            return await semantic_memory.reindex(req.limit)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


# ----------------------------------------------------------------------------
# 去重清理：扫描同类别内标题高度重合的档案条目，保留最丰富的一条
# ----------------------------------------------------------------------------
@router.post("/memory/dedup")
async def dedup_memory():
    """扫描档案库重复条目并清理（保留每组中文本最长/最丰富的一条）。

    匹配规则与写入去重一致：归一化后相等 / 短串包含（≥6字）/
    字符 bigram 包含系数 ≥0.8。返回合并明细，供前端/日志审阅。
    """
    items = await semantic_memory.list_all()
    by_cat: dict[str, list] = {}
    for it in items:
        by_cat.setdefault(it.category or "other", []).append(it)

    def title_of(it: MemoryItem) -> str:
        return semantic_memory._norm_title(it.metadata.get("title") or it.text or "")

    def grams(s: str) -> set:
        return semantic_memory._bigrams(s)

    def is_dup(a: str, b: str) -> bool:
        if not a or not b:
            return False
        similar = (
            a == b
            or (len(a) >= 6 and len(b) >= 6 and (a in b or b in a))
            or semantic_memory._high_bigram_overlap(a, b)
        )
        return bool(similar and award_features_compatible(a, b))

    removed: list[dict] = []
    groups: list[dict] = []
    for cat, pool in by_cat.items():
        pool.sort(key=lambda x: x.created_at)
        kept: list[MemoryItem] = []
        for it in pool:
            t = title_of(it)
            hit = next((kp for kp in kept if is_dup(t, title_of(kp))), None)
            if hit is None:
                kept.append(it)
                continue
            # 组内保留文本更丰富的那条
            if len(semantic_memory._norm_title(it.text or "")) > len(semantic_memory._norm_title(hit.text or "")):
                removed.append({"id": hit.id, "category": cat,
                                "title": hit.metadata.get("title") or hit.text[:40]})
                kept.remove(hit)
                kept.append(it)
                groups.append({"kept": {"id": it.id, "title": it.metadata.get("title") or it.text[:40]},
                               "removed": hit.metadata.get("title") or hit.text[:40]})
            else:
                removed.append({"id": it.id, "category": cat,
                                "title": it.metadata.get("title") or it.text[:40]})
                groups.append({"kept": {"id": hit.id, "title": hit.metadata.get("title") or hit.text[:40]},
                               "removed": it.metadata.get("title") or it.text[:40]})
    for r in removed:
        await semantic_memory.delete(r["id"])
    if removed:
        await bus.publish({
            "type": "system.info", "memory_type": "semantic", "storage_tier": "long",
            "summary": f"🧹 档案去重完成：清理 {len(removed)} 条重复条目",
            "data": {"removed": len(removed)},
        })
    return {"removed_count": len(removed), "removed": removed, "groups": groups}

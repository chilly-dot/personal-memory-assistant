"""独立的本地待办存储；不复用档案向量索引，状态以此文件为准。"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .config import DATA_DIR
from .runtime_paths import account_id
from .memory.schema import Attachment, MAX_ATTACHMENTS


LOCAL_TZ = timezone(timedelta(hours=8))
Priority = Literal["low", "normal", "high", "critical"]
Repeat = Literal["none", "daily", "weekly", "monthly"]
Status = Literal["pending", "completed"]


def local_now() -> datetime:
    return datetime.now(LOCAL_TZ)


def clean_due(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    raw = str(value).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})?)?", raw):
        raise ValueError("截止时间须为有效ISO日期或时间，如 YYYY-MM-DDTHH:MM，可带秒和时区")
    try:
        offset=re.search(r'[+-]\d{2}:(\d{2})$',raw)
        if offset and int(offset[1])>=60:
            raise ValueError('时区分钟无效')
        parsed = datetime.fromisoformat(raw.replace('Z','+00:00'))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(LOCAL_TZ)
    except (ValueError, OverflowError) as exc:
        raise ValueError("截止时间无效") from exc
    if 'T' not in raw:
        return raw
    # The UI and reminder store use minute precision in China standard time.
    return parsed.replace(tzinfo=None).isoformat(timespec='minutes')


class TodoTimePoint(BaseModel):
    label: str = Field(min_length=1,max_length=80)
    at: str = Field(min_length=10,max_length=40,description='原文明确时间；日期未知不填，未说明钟点只填YYYY-MM-DD')
    evidence: str = Field(default='',max_length=300)
    origin: Literal['provided','rules','repeat'] = 'provided'

    @field_validator('at')
    @classmethod
    def valid_at(cls,value):
        result=clean_due(value)
        if not result:raise ValueError('关键时间不能为空')
        return result


class TodoInput(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    notes: str = Field(default="", max_length=2000)
    due_at: str | None = Field(default=None,description='明确截止日期或活动时间；ISO日期/时间，可含秒和时区，程序统一转为北京时间分钟精度；未说明则null')
    priority: Priority = "normal"
    priority_mode: Literal['auto','manual'] = 'auto'
    priority_reason: str = Field(default='',max_length=500,description='自动判断的重要程度及后果理由；不能只看关键词，不将闲聊或背景中提到考试当成考试任务')
    time_points: list[TodoTimePoint] = Field(default_factory=list,max_length=20,description='报名截止、提交、考试开始等独立关键时间及原文依据；不编造缺失时间')
    alarm_enabled: bool = True
    repeat: Repeat = "none"
    attachments: list[Attachment] = Field(default_factory=list, max_length=MAX_ATTACHMENTS)

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("待办标题不能为空")
        return value

    @field_validator("due_at")
    @classmethod
    def due_is_local_iso(cls, value: str | None) -> str | None:
        return clean_due(value)

    @model_validator(mode="after")
    def repeat_needs_due(self):
        if self.repeat != "none" and not self.due_at:
            raise ValueError("重复待办需要截止时间")
        if len({a.file_id for a in self.attachments}) != len(self.attachments):
            raise ValueError("待办附件不能重复")
        return self


class TodoPatch(BaseModel):
    expected_revision: int | None = Field(default=None,ge=1)
    title: str | None = Field(default=None, max_length=180)
    notes: str | None = Field(default=None, max_length=2000)
    due_at: str | None = None
    priority: Priority | None = None
    priority_mode: Literal['auto','manual'] | None = None
    priority_reason: str | None = Field(default=None,max_length=500)
    time_points: list[TodoTimePoint] | None = Field(default=None,max_length=20)
    alarm_enabled: bool | None = None
    repeat: Repeat | None = None
    attachments: list[Attachment] | None = None


class TodoBatch(BaseModel):
    items: list[TodoInput] = Field(min_length=1, max_length=12,
        description='按行动拆分的待办；累计次数目标作为一项，次数、范围、阶段期限及禁止事项写在notes，不生成重复任务')
    attach_current_files: bool = False

    @model_validator(mode='after')
    def distinct_titles(self):
        titles = [re.sub(r'\s+', '', item.title) for item in self.items]
        if len(set(titles)) != len(titles):
            raise ValueError('待办标题重复，请合并相同事项')
        return self


class TodoItem(TodoInput):
    # A chat-created item may hold more files than a manual entry form.
    attachments: list[Attachment] = Field(default_factory=list)
    revision: int = Field(default=1,ge=1)
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    status: Status = "pending"
    source: Literal["manual", "chat", "repeat"] = "manual"
    source_id: str | None = None
    series_id: str | None = None
    anchor_day: int | None = None
    memory_id: str | None = None
    # References never confer ownership. Only memory_id is a writable todo mirror.
    reference_memory_ids: list[str] = Field(default_factory=list, max_length=50)
    created_at: int = Field(default_factory=lambda: int(local_now().timestamp() * 1000))
    updated_at: int = Field(default_factory=lambda: int(local_now().timestamp() * 1000))
    completed_at: int | None = None
    priority_origin: Literal['manual','ai','rules','legacy'] = 'legacy'
    intelligence_version: int = 0
    time_warnings: list[str] = Field(default_factory=list,max_length=20)


def is_overdue(item: TodoItem, now: datetime | None = None) -> bool:
    if item.status != "pending" or not item.due_at:
        return False
    now = now or local_now()
    if "T" in item.due_at:
        due = datetime.fromisoformat(item.due_at).replace(tzinfo=LOCAL_TZ)
        return due < now
    return date.fromisoformat(item.due_at) < now.date()


def next_due(due_at: str, repeat: Repeat, today: date | None = None, anchor_day: int | None = None) -> str:
    """完成重复项后安排下次；跳过已过去的周期，月度保留原日数上限。"""
    today = today or local_now().date()
    base = date.fromisoformat(due_at[:10])
    suffix = due_at[10:]
    if repeat == "daily":
        step = max(1, (today - base).days // 1 + 1)
        target = base + timedelta(days=step)
    elif repeat == "weekly":
        step = max(1, (today - base).days // 7 + 1)
        target = base + timedelta(weeks=step)
    elif repeat == "monthly":
        # 每月按原日数推进；31 日落在短月时取当月最后一天。
        original_day = anchor_day or base.day
        months = 1
        while True:
            year = base.year + (base.month - 1 + months) // 12
            month = (base.month - 1 + months) % 12 + 1
            target = date(year, month, min(original_day, monthrange(year, month)[1]))
            if target > today:
                break
            months += 1
    else:
        raise ValueError("非重复待办没有下一次")
    return target.isoformat() + suffix


class TodoConflict(ValueError):
    def __init__(self,item):
        super().__init__('这条待办已在其他窗口更新，请核对后再保存')
        self.current=item.model_dump(mode='json')


class TodoStore:
    def __init__(self, path: Path | None = None):
        if path is not None:
            self.path = path
        elif os.environ.get("PM_TODOS_PATH") and not account_id.get():
            self.path = Path(os.environ["PM_TODOS_PATH"])
        else:
            self.path = DATA_DIR / "todos.json"
        self.lock = threading.RLock()

    @property
    def database(self):
        from .persistence.core_store import CoreStore
        if self.path == DATA_DIR / "todos.json":
            return CoreStore(self.path.parent)
        return CoreStore(self.path.parent, todo_path=self.path)

    def _read(self) -> list[TodoItem]:
        from .todo_intelligence import enrich
        result=[];changed=False
        for row in self.database.read('todos'):
            item=TodoItem.model_validate(row)
            if item.intelligence_version<2:
                # Old explicit high/low priorities may have been chosen by the user.
                if item.intelligence_version==0 and item.priority!='normal':item.priority_mode='manual'
                enrich(item);changed=True
            result.append(item)
        if changed:self._write(result)
        return result

    def _write(self, items: list[TodoItem]) -> None:
        previous={row['id']:TodoItem.model_validate(row) for row in self.database.read('todos')}
        for item in items:
            before=previous.get(item.id)
            if before:
                changed=item.model_dump(exclude={'revision'})!=before.model_dump(exclude={'revision'})
                item.revision=before.revision+int(changed)
        self.database.replace('todos', [item.model_dump(mode='json') for item in items])

    def list(self, status: str = "pending", q: str = "") -> list[TodoItem]:
        with self.lock, self.database.transaction():
            items = self._read()
        if status != "all":
            items = [it for it in items if it.status == status]
        if q.strip():
            needle = q.strip().casefold()
            items = [it for it in items if needle in (it.title + " " + it.notes + " " + " ".join(a.filename for a in it.attachments)).casefold()]
        pending = [it for it in items if it.status == "pending"]
        completed = [it for it in items if it.status == "completed"]
        from .todo_intelligence import urgency
        now=local_now()
        pending.sort(key=lambda it:(-urgency(it,now)['score'],it.due_at or '9999',-it.created_at))
        completed.sort(key=lambda it: -(it.completed_at or 0))
        items = pending + completed
        return items

    def get(self, item_id: str) -> TodoItem | None:
        with self.lock, self.database.transaction():
            return next((it for it in self._read() if it.id == item_id), None)

    def create(self, data: TodoInput, *, source: str = "manual", source_id: str | None = None, judgement='local', reference_id=None) -> TodoItem:
        with self.lock, self.database.transaction():
            items = self._read()
            if source_id:
                existing = next((it for it in items if it.source_id == source_id), None)
                if existing:
                    return existing
            item = TodoItem(**data.model_dump(), source=source, source_id=source_id)
            if reference_id:
                item.reference_memory_ids = [reference_id]
            self._enrich_new(item,data,ai=judgement=='ai' or source=='chat')
            item.series_id = item.id if item.repeat != "none" else None
            item.anchor_day = int(item.due_at[8:10]) if item.repeat == "monthly" and item.due_at else None
            items.append(item)
            self._write(items)
            return item

    def create_many(self, data: list[TodoInput], *, source: str = 'manual', source_id: str,
                    item_source_ids: list[str] | None = None, judgement='local') -> list[TodoItem]:
        """Validate the whole batch, commit once, and reuse ids on approval retries."""
        batch = TodoBatch(items=data)
        if item_source_ids is not None and (len(item_source_ids) != len(batch.items)
                or any(not isinstance(key,str) or not key for key in item_source_ids)
                or len(set(item_source_ids)) != len(item_source_ids)):
            raise ValueError('待办幂等标识须逐项对应且不能重复')
        with self.lock, self.database.transaction():
            items = self._read()
            results = []
            changed = False
            for index, value in enumerate(batch.items):
                key = item_source_ids[index] if item_source_ids is not None else f'{source_id}:{index}'
                item = next((it for it in items if it.source_id == key), None)
                if item is None:
                    item = TodoItem(**value.model_dump(), source=source, source_id=key)
                    self._enrich_new(item,value,ai=judgement=='ai' or source=='chat')
                    item.series_id = item.id if item.repeat != 'none' else None
                    item.anchor_day = int(item.due_at[8:10]) if item.repeat == 'monthly' and item.due_at else None
                    items.append(item)
                    changed = True
                results.append(item)
            if changed:
                self._write(items)
            return results

    @staticmethod
    def _enrich_new(item,data,*,ai=False):
        from .todo_intelligence import enrich
        if 'priority' in data.model_fields_set and 'priority_mode' not in data.model_fields_set and data.priority!='normal':item.priority_mode='manual'
        if item.priority_mode=='auto' and item.priority_reason and ai:item.priority_origin='ai'
        enrich(item)

    def update(self, item_id: str, patch: TodoPatch, *, origin='manual') -> TodoItem | None:
        with self.lock, self.database.transaction():
            items = self._read()
            for index, item in enumerate(items):
                if item.id != item_id:
                    continue
                if patch.expected_revision is not None and patch.expected_revision!=item.revision:
                    raise TodoConflict(item)
                values = item.model_dump()
                values.update(patch.model_dump(exclude_unset=True,exclude={'expected_revision'}))
                supplied=patch.model_fields_set
                if origin=='agent' and item.priority_mode=='manual' and supplied & {'priority','priority_mode','priority_reason'}:
                    raise ValueError('该事项优先级已由用户锁定，请在待办页解除手动锁定后再自动判断')
                if origin=='manual' and 'priority' in supplied and 'priority_mode' not in supplied:values['priority_mode']='manual'
                if values.get('priority_mode')=='auto':
                    values['priority_origin']='ai' if origin=='agent' and 'priority_reason' in supplied and patch.priority_reason else 'rules'
                    if values['priority_origin']=='rules':values['priority_reason']=''
                values["updated_at"] = int(local_now().timestamp() * 1000)
                updated = TodoItem.model_validate(values)
                from .todo_intelligence import enrich
                enrich(updated)
                if updated.repeat != "none" and not updated.series_id:
                    updated.series_id = updated.id
                if updated.repeat == "monthly" and (item.repeat != "monthly" or updated.due_at != item.due_at):
                    updated.anchor_day = int(updated.due_at[8:10])
                elif updated.repeat != "monthly":
                    updated.anchor_day = None
                items[index] = updated
                self._write(items)
                if origin=='manual' and updated.priority_mode=='manual' and (updated.priority!=item.priority or item.priority_mode!='manual'):
                    from .todo_alarms import AlarmStore
                    AlarmStore(root=self.path.parent,store=self).remember_correction(item,updated)
                return updated
        return None

    def link_memory(self, item_id: str, memory_id: str) -> TodoItem | None:
        """记录与聊天创建的档案条目的关联，不开放给普通 PATCH。"""
        with self.lock, self.database.transaction():
            items = self._read()
            for item in items:
                if item.id == item_id:
                    item.memory_id = memory_id
                    item.updated_at = int(local_now().timestamp() * 1000)
                    self._write(items)
                    return item
        return None

    def complete(self, item_id: str, *, expected_revision=None) -> tuple[TodoItem, TodoItem | None] | None:
        with self.lock, self.database.transaction():
            items = self._read()
            item = next((it for it in items if it.id == item_id), None)
            if not item:
                return None
            if expected_revision is not None and item.revision != expected_revision:
                raise TodoConflict(item)
            if item.status == "completed":
                return item, next((it for it in items if it.source_id == item.id), None)
            stamp = int(local_now().timestamp() * 1000)
            item.status = "completed"
            item.completed_at = stamp
            item.updated_at = stamp
            following = None
            if item.repeat != "none" and item.due_at:
                following = TodoItem(
                    title=item.title, notes=item.notes,
                    due_at=next_due(item.due_at, item.repeat, anchor_day=item.anchor_day),
                    priority=item.priority, repeat=item.repeat,
                    priority_mode=item.priority_mode,priority_reason=item.priority_reason,priority_origin=item.priority_origin,
                    attachments=item.attachments, reference_memory_ids=list(item.reference_memory_ids),
                    source="repeat", source_id=item.id, series_id=item.series_id or item.id,
                    anchor_day=item.anchor_day,
                )
                from .todo_intelligence import enrich,shift_points
                following.time_points=shift_points(item.time_points,item.due_at,following.due_at)
                following.alarm_enabled=item.alarm_enabled
                enrich(following)
                items.append(following)
            self._write(items)
            return item, following

    def delete(self, item_id: str) -> bool:
        with self.lock, self.database.transaction():
            items = self._read()
            kept = [it for it in items if it.id != item_id]
            if len(kept) == len(items):
                return False
            self._write(kept)
            return True


from .runtime_paths import ScopedProxy
todo_store = ScopedProxy(TodoStore)

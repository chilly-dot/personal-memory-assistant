"""Suggest categories locally. Only confirmed, unchanged records may be reclassified."""
from collections import Counter
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..memory import categories, semantic_memory
from ..memory.knowledge import fingerprint, locks
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/organizer')
RULES = {
    '个人信息': ('出生日期','联系方式','家庭住址','身份证','籍贯','个人信息'),
    '荣誉奖项': ('获奖','奖学金','一等奖','二等奖','三等奖','优秀学生','荣誉称号'),
    '工作经历': ('实习经历','工作经历','入职','离职','任职','岗位职责','实习证明'),
    '项目经历': ('项目经历','项目名称','项目方案','项目验收','项目报告','项目负责人','项目计划','项目开发'),
    '技能证书': ('资格证书','技能证书','职业资格','等级证书','英语四级','英语六级','计算机二级','驾驶证'),
    '偏好习惯': ('我喜欢','我习惯','不喜欢','偏好','饮食习惯','作息习惯'),
    '课堂笔记': ('课堂笔记','课程笔记','课堂作业','课程讲义','课堂小结'),
}


class Empty(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Reference(Empty):
    id: str = Field(min_length=1,max_length=160)
    fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')


class Batch(Empty):
    items: list[Reference] = Field(min_length=1,max_length=50)
    category: str = Field(min_length=1,max_length=100)
    confirmed: Literal[True]


def suggestion(item, catalogue):
    title = str(item.metadata.get('title') or '')
    primary = ' '.join([title,*item.tags,*(a.filename for a in item.attachments)]).casefold()
    body = item.text[:12000].casefold()
    candidates = []
    for category in catalogue:
        name = category['name']
        keys = set(RULES.get(name, ()))
        if len(name) >= 2:
            keys.add(name)
        hits = sorted((k for k in keys if k.casefold() in primary or k.casefold() in body),
                      key=lambda k:(k.casefold() not in primary,-len(k),k))
        if hits:
            candidates.append((sum(3 if k.casefold() in primary else 1 for k in hits),category['id'],hits))
    candidates.sort(reverse=True)
    if not candidates:
        return None, '没有明确的分类线索'
    if len(candidates)>1 and candidates[0][0] == candidates[1][0]:
        return None, '匹配多个分类，请核对'
    return candidates[0][1], '匹配「'+'、'.join(candidates[0][2][:3])+'」'


async def inventory(q='', category='', offset=0, counts_only=False):
    catalogue = [r for r in categories.catalogue() if r['id']!='other']
    pending = [r for r in await semantic_memory.list_all() if not r.category or r.category=='other']
    counts = Counter()
    matches = []
    for item in sorted(pending, key=lambda r:r.updated_at,reverse=True):
        target, reason = suggestion(item,catalogue)
        counts[target or 'manual'] += 1
        if counts_only or (category and category != (target or 'manual')):
            continue
        title = str(item.metadata.get('title') or item.summary or item.text[:48])
        if q.strip().casefold() not in ' '.join([title,item.text,*item.tags,*(a.filename for a in item.attachments)]).casefold():
            continue
        matches.append((item,title,target,reason))
    totals = dict(pending=len(pending), suggested=len(pending)-counts['manual'], manual=counts['manual'])
    if counts_only:
        return totals
    rows = [dict(id=r.id, fingerprint=fingerprint(r), title=title[:180], excerpt=r.text[:360],
                 files=[a.filename for a in r.attachments[:3]], count=len(r.attachments),
                 target=target, reason=reason) for r,title,target,reason in matches[offset:offset+20]]
    return dict(items=rows, total=len(matches), totals=totals, counts=counts,
                categories=[dict(id=r['id'],name=r['name']) for r in catalogue])


@router.get('')
async def listing(q: str=Query('',max_length=120), category: str=Query('',max_length=100),
                  offset: int=Query(0,ge=0)):
    return await inventory(q, category, offset)


@router.post('/{action}')
async def apply(action: Literal['apply','undo'], req: Batch):
    async with locks.instance():
        catalogue = {r['id'] for r in categories.catalogue() if r['id']!='other'}
        if req.category not in catalogue or len({r.id for r in req.items})!=len(req.items):
            raise HTTPException(422,'分类无效或包含重复项目')
        source, target = ('other', req.category) if action=='apply' else (req.category, 'other')
        current = {r.id:r for r in await semantic_memory.list_all()}
        for ref in req.items:
            row = current.get(ref.id)
            if not row or (row.category or 'other')!=source or fingerprint(row)!=ref.fingerprint:
                raise HTTPException(409,'所选记忆已变化，请刷新后重新核对。本批未修改。')
            if action=='undo':
                history = row.metadata.get('history') or []
                if not history or (history[-1].get('category') or 'other')!='other':
                    raise HTTPException(409,'无法撤销这次分类，请到记忆库核对')
        updated = await semantic_memory.reclassify([r.id for r in req.items],target)
        saved = {r.id:r for r in await semantic_memory.list_all()}
        return dict(updated=updated, items=[dict(id=r.id, fingerprint=fingerprint(saved[r.id])) for r in req.items])


def register(registry):
    async def read(task, args):
        return await inventory(counts_only=True)
    registry.register(ToolSpec('organizer_counts','查看未分类记忆、可建议分类和待核对数量，不返回正文',
                               Empty,'read',read))

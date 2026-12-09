"""Account-local, reviewable job-specific resume selection.

Models select literal excerpts; they never supply personal facts. Saved plans freeze
their input so later memory edits cannot silently change an approved selection.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import httpx
from datetime import datetime
from uuid import uuid4

from pydantic import BaseModel, Field

from .llm.client import llm_client
from .llm.prompts import RESUME_ROLE_PLAN_PROMPT
from .resume_layout import new_resume_defaults
from .resumegen import parse_json, source_text, structure_draft

FIELDS = {'education': 'school', 'projects': 'projectName', 'workExperience': 'company',
          'skills': 'skillName', 'honors': 'honorName'}
CUSTOM = {'student': '学生工作与组织经历', 'lab': '实验室管理经历',
          'technical': '相关技术能力', 'other': '其他相关经历'}
SECTIONS = set(FIELDS) | {'custom:' + key for key in CUSTOM}


class PlanInput(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    jd: str = Field(default='', max_length=16000)
    research: bool = False
    direction: str = Field(default='ai-app', pattern=r'^(ai-app|algorithm)$')
    draft: dict | None = None


class SelectionInput(BaseModel):
    selected_ids: list[str] = Field(max_length=200)
    confirmed_research: bool = False


def plan_path(identity):
    from .api.resume import _resumes_dir
    if not re.fullmatch(r'rp-[a-f0-9]{24}', identity):
        raise ValueError('岗位素材方案编号无效')
    return _resumes_dir() / '_plans' / (identity + '.json')


def load_plan(identity):
    path = plan_path(identity)
    if not path.exists():
        raise ValueError('岗位素材方案不存在，请重新分析')
    return json.loads(path.read_text(encoding='utf-8'))


def public_plan(plan):
    return {key: plan[key] for key in ('id', 'title', 'jd', 'direction', 'research', 'sources',
                                      'summary', 'gaps', 'candidates', 'created_at')}


def merge_materials(memory, current):
    result = copy.deepcopy(memory)
    result['projects'] = result.get('projects', []) + result.pop('pendingProjects', [])
    if not current:
        return result
    # User-edited material takes precedence; original resumes stay untouched.
    result['personalInfo'].update({k: v for k, v in current.get('personalInfo', {}).items() if v})
    for key, title in FIELDS.items():
        incoming = copy.deepcopy(current.get(key, []))
        if key == 'projects':
            incoming += copy.deepcopy(current.get('pendingProjects', []))
        names = {str(row.get(title, '')).strip() for row in incoming}
        result[key] = incoming + [row for row in result.get(key, []) if str(row.get(title, '')).strip() not in names]
    custom = copy.deepcopy(current.get('customSections', []))
    names = {row.get('id') for row in custom}
    used = {(str(item.get('title') or '').strip(), str(item.get('description') or '').strip())
            for section in custom for item in section.get('items', [])}
    for section in result.get('customSections', []):
        if section.get('id') in names:
            continue
        section['items'] = [item for item in section.get('items', []) if
                            (str(item.get('title') or '').strip(), str(item.get('description') or '').strip()) not in used]
        if section['items']:
            custom.append(section)
    result['customSections'] = custom
    if current.get('resumeSetting'):
        result['resumeSetting'] = copy.deepcopy(current['resumeSetting'])
    return result


def candidates_of(draft):
    result = []
    for key, field in FIELDS.items():
        for index, row in enumerate(draft.get(key, [])):
            if not isinstance(row, dict):
                continue
            text = source_text(row) if key == 'projects' else '\n'.join(
                str(row.get(f) or '') for f in (field, 'position', 'degree', 'major', 'description'))
            if not text.strip():
                continue
            result.append({'id': f'{key}:{index}', 'origin': key, 'title': str(row.get(field) or '未命名经历'),
                           'text': text[:12000], 'item': copy.deepcopy(row)})
    for section in draft.get('customSections', []):
        if not isinstance(section, dict):
            continue
        for index, row in enumerate(section.get('items', [])):
            text = '\n'.join(str(row.get(f) or '') for f in ('title', 'description'))
            if text.strip():
                result.append({'id': f'custom:{section["id"]}:{index}', 'origin': 'custom',
                               'title': str(row.get('title') or section.get('title') or '其他经历'),
                               'text': text[:12000], 'item': copy.deepcopy(row)})
    if len(result) > 200:
        raise ValueError('素材超过200条，请缩小素材范围后重试')
    if len({row['id'] for row in result}) != len(result):
        raise ValueError('素材板块编号重复，请检查自定义板块')
    if sum(len(row['text']) for row in result) > 150000:
        raise ValueError('素材文字过多，请整理或缩小素材范围后重试')
    return result


async def create_plan(payload: PlanInput, *, base=None):
    from .api.resume import memory_draft, _atomic_write_json
    if not payload.title.strip():
        raise ValueError('请填写具体岗位名称')
    jd = payload.jd.strip()
    research, sources = False, []
    if not jd:
        if not payload.research:
            raise ValueError('请补充岗位通知或职责要求，也可以选择“调查岗位要求”')
        from .role_research import research_role
        jd, sources = await research_role(payload.title.strip())
        research = True
    draft = base if base is not None else (await memory_draft(payload.direction, structure=False))['draft']
    draft = merge_materials(draft, payload.draft)
    rows = candidates_of(draft)
    context = {'title': payload.title, 'jd': jd, 'researched': research,
               'candidates': [{k: row[k] for k in ('id', 'origin', 'title', 'text')} for row in rows]}
    try:
        raw = parse_json(await llm_client.chat([
            {'role': 'system', 'content': RESUME_ROLE_PLAN_PROMPT},
            {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}], max_tokens=6500, temperature=.1))
    except (httpx.HTTPError, RuntimeError, KeyError):
        raise ValueError('岗位素材分析未完成，请检查文字模型配置与网络后重试') from None
    if not isinstance(raw, dict) or not isinstance(raw.get('items'), list):
        raise ValueError('岗位素材分析格式无效，请重试')
    decisions = {}
    by_id = {row['id']: row for row in rows}
    for item in raw['items']:
        if not isinstance(item, dict) or item.get('id') not in by_id or item['id'] in decisions:
            raise ValueError('岗位分析返回了未知或重复素材，请重试')
        status = item.get('status')
        section = item.get('section')
        quote = str(item.get('quote') or '').strip()
        if status not in ('main', 'support', 'exclude') or section not in SECTIONS:
            raise ValueError('岗位分析返回了无效的用途或板块，请重试')
        row = by_id[item['id']]
        if status != 'exclude' and (not quote or quote not in row['text']):
            raise ValueError('推荐内容缺少原文依据，请重新分析')
        # Never re-label education, awards or a project as a factual employment record.
        if section in FIELDS and section != row['origin']:
            raise ValueError('推荐内容改变了经历类型，请重新分析')
        decisions[item['id']] = {'status': status, 'section': section, 'quote': quote[:2000],
                                  'reason': str(item.get('reason') or '请核对与岗位的相关性')[:600]}
    public = []
    for row in rows:
        choice = decisions.get(row['id'], {'status': 'exclude', 'section': row['origin'] if row['origin'] in FIELDS else 'custom:other',
                                           'quote': '', 'reason': '模型未确认相关性，默认不采用'})
        public.append({k: row[k] for k in ('id', 'origin', 'title', 'text')} | choice)
    plan = {'id': 'rp-' + uuid4().hex[:24], 'title': payload.title.strip(), 'jd': jd,
            'direction': payload.direction, 'research': research, 'sources': sources,
            'summary': str(raw.get('summary') or '按岗位职责选择素材')[:1500],
            'gaps': [str(v)[:400] for v in (raw.get('gaps') if isinstance(raw.get('gaps'), list) else []) if isinstance(v, str)][:20],
            'candidates': public, 'materials': rows, 'draft': draft,
            'created_at': datetime.now().astimezone().isoformat(timespec='seconds')}
    _atomic_write_json(plan_path(plan['id']), plan)
    return public_plan(plan)


async def generate_plan(identity, selection: SelectionInput):
    plan = load_plan(identity)
    if plan['research'] and not selection.confirmed_research:
        raise ValueError('请先核对调查来源与岗位要求，再确认采用')
    if len(set(selection.selected_ids)) != len(selection.selected_ids):
        raise ValueError('选中的素材不能重复')
    choices = {row['id']: row for row in plan['candidates']}
    if any(key not in choices for key in selection.selected_ids):
        raise ValueError('选中了不属于本方案的素材')
    state = new_resume_defaults({'personalInfo': copy.deepcopy(plan['draft'].get('personalInfo', {})),
                                **{key: [] for key in FIELDS}, 'summary': '', 'customSections': []},
                               plan['direction'], plan['jd'])
    state['resumeSetting'] = copy.deepcopy(plan['draft'].get('resumeSetting') or state['resumeSetting'])
    if plan['draft'].get('career', {}).get('pageMode') in ('single', 'multi'):
        state['career']['pageMode'] = plan['draft']['career']['pageMode']
    state['personalInfo']['applicationPosition'] = plan['title']
    customs = {}
    for row in plan['materials']:
        if row['id'] not in selection.selected_ids:
            continue
        choice = choices[row['id']]
        item = copy.deepcopy(row['item'])
        section = choice['section']
        quote = choice['quote'] or row['text']  # Explicitly restoring an excluded item is a user choice.
        if section.startswith('custom:'):
            key = section.split(':', 1)[1]
            customs.setdefault(key, {'id': 'role-' + key, 'title': CUSTOM[key], 'visible': True, 'items': []})
            customs[key]['items'].append({'title': row['title'],
                'date': item.get('date') or '—'.join(str(item.get(k) or '') for k in ('startDate', 'endDate')).strip('—'),
                'description': quote})
        else:
            if section in ('workExperience', 'honors'):
                item['description'] = quote
            if section == 'projects':
                item['included'] = True
            item['id'] = len(state[section]) + 1
            state[section].append(item)
    state['customSections'] = list(customs.values())
    state['sectionOrder'] = ['personalInfo', 'education'] + ['custom:' + section['id'] for section in state['customSections']] + [
        'workExperience', 'projects', 'skills', 'honors', 'summary']
    state['sectionConfig'] = {key: {'visible': bool(state.get(key))} for key in FIELDS}
    state['sectionConfig']['summary'] = {'visible': False}
    # Management/student work is not subject to the technical project metric gate.
    if state['projects']:
        state = await structure_draft(state, plan['direction'], plan['jd'])
    state['career']['rolePlanId'] = identity
    state['career']['roleTitle'] = plan['title']
    state['career']['jd'] = plan['jd']
    state['career']['selectedMaterialIds'] = selection.selected_ids
    state['career']['researchSources'] = plan['sources']
    state['career']['gaps'] = plan['gaps']
    from .api.resume import _validate_resume_payload
    _validate_resume_payload(state)
    return state


async def save_plan(identity, selection: SelectionInput):
    from .api.resume import _atomic_write_json, _resume_file, _read_resume_file
    plan = load_plan(identity)
    # A retried confirmation returns the saved version, preserving workshop edits.
    fingerprint = hashlib.sha256(json.dumps(selection.model_dump(), sort_keys=True).encode()).hexdigest()[:12]
    rid = 'r-role-' + identity[3:] + '-' + fingerprint
    path = _resume_file(rid)
    if path.exists():
        return {'resume_id': rid, 'view': 'resume', 'draft': _read_resume_file(path)['state']}
    state = await generate_plan(identity, selection)
    if not path.exists():
        _atomic_write_json(path, {'name': (plan['title'] + ' · 岗位版')[:60], 'state': state})
    return {'resume_id': rid, 'view': 'resume', 'draft': state}

"""Shared reference layout defaults and optional sections; never rewrites facts."""
import copy
import re

DEFAULT_ORDER = ['personalInfo', 'education', 'projects', 'workExperience', 'skills', 'honors', 'summary']
INFO_FIELDS = [('birthDate', '出生年月'), ('phone', '电话'), ('hometown', '籍贯'),
               ('email', '邮箱'), ('politicalStatus', '政治面貌'), ('wechat', '微信'),
               ('gender', '性别'), ('age', '年龄'), ('university', '学校'),
               ('major', '专业'), ('website', '个人网站'), ('applicationPosition', '求职意向')]
REFERENCE_LABELS = {'intro': '项目概述', 'stack': '技术栈', 'work': '核心工作',
                    'challenge': '技术难点', 'results': '项目成果'}


def new_resume_defaults(data=None, direction='ai-app', jd=''):
    state = copy.deepcopy(data or {})
    state['career'] = {'direction': direction, 'jd': jd, 'pageMode': 'single', **(state.get('career') or {})}
    state['resumeSetting'] = {'currentTemplate': 'pro-reference', 'singleAccent': '#597DA5',
                              'singleShowAvatar': True, 'fontSize': 14, **(state.get('resumeSetting') or {})}
    state.setdefault('sectionOrder', list(DEFAULT_ORDER))
    state.setdefault('sectionConfig', {})
    state.setdefault('customSections', [])
    if state['resumeSetting']['currentTemplate'] == 'pro-reference':
        for project in state.get('projects', []) + state.get('pendingProjects', []):
            if not project.get('referenceFormatApplied'):
                project['blocks'] = reference_blocks(project)
                project['referenceFormatApplied'] = True
    return state


def custom_sections(data):
    result = {}
    for section in data.get('customSections') or []:
        if not isinstance(section, dict):
            continue
        sid = str(section.get('id') or '')
        if re.fullmatch(r'[A-Za-z0-9_-]{1,64}', sid) and 'custom:' + sid not in result:
            result['custom:' + sid] = section
    return result


def section_order(data):
    custom = custom_sections(data)
    allowed = set(DEFAULT_ORDER) | set(custom)
    # Omitted built-in keys in existing exports remain omitted for compatibility.
    order = data.get('sectionOrder') or DEFAULT_ORDER
    return list(dict.fromkeys(k for k in [*order, *custom] if isinstance(k, str) and k in allowed))


def section_options(data, key, fallback):
    config = (data.get('sectionConfig') or {}).get(key) or {}
    custom = custom_sections(data).get(key, {})
    title = str(config.get('title') or custom.get('title') or fallback).strip()[:40] or fallback
    return title, config.get('visible') is not False and custom.get('visible') is not False


def personal_fields(data):
    info = data.get('personalInfo') or {}
    hidden = set((data.get('resumeSetting') or {}).get('hiddenPersonalFields') or [])
    return [(key, label, str(info[key]).strip()) for key, label in INFO_FIELDS
            if key not in hidden and str(info.get(key) or '').strip()]


def reference_blocks(project):
    from .resumegen import blocks_of, LABELS
    blocks = blocks_of(project)
    for block in blocks:
        if block['label'] == LABELS[block['key']]:
            block['label'] = REFERENCE_LABELS[block['key']]
    order = ['intro', 'stack', 'work', 'challenge', 'results']
    return blocks if project.get('referenceFormatApplied') else sorted(blocks, key=lambda b: order.index(b['key']))

"""Actionable validation feedback without echoing private input values."""
from __future__ import annotations

from copy import deepcopy

from pydantic import ValidationError


def validation_feedback(exc: Exception, tool: str = '') -> dict:
    errors = []
    from .task_plan import WorkflowError
    if isinstance(exc,WorkflowError):
        return {'code':exc.code,'tool':tool,'error':exc.hint,
                'errors':[{'field':exc.field,'type':exc.code,'hint':exc.hint}],
                'guidance':'查看task_checklist和真实工具结果，保留已完成项目，不要通过改写结束语或缩减清单跳过未完成项目'}
    from .document_evidence import EvidenceError
    if isinstance(exc,EvidenceError):
        feedback={'code':exc.code,'tool':tool,'error':exc.hint,
                'errors':[{'field':exc.field,'type':exc.code,'hint':exc.hint}],
                'guidance':'保留已完成的工具结果，对照原文同时修正message和citations；claim从最终message逐字复制。'
                           '若已读取资料未说明所问事实，用outcome=not_found、citations=[]说明实际读取范围及未知，'
                           '不要用无关数字或引文证明不存在的规定；另行陈述的确定事实仍需匹配引文。不要重复创建待办或文档。'
                           'available_source_ids仅列出已读来源；citation_index和invalid_source_indexes从0开始。选择已读ID仍需逐字匹配引文并核对该条事实。'}
        for name in ('available_source_ids','available_sources_truncated','citation_index','invalid_source_indexes'):
            if hasattr(exc,name):feedback[name]=getattr(exc,name)
        return feedback
    if getattr(exc, 'code', '').startswith('MODEL_'):
        return {'code':exc.code,'tool':tool,'error':exc.hint,
                'errors':[{'field':'$','type':exc.code,'hint':exc.hint}],
                'guidance':'此次响应尚未执行；请返回完整结果，不能将截断内容当作成功'}
    if isinstance(exc, ValidationError):
        for error in exc.errors(include_input=False, include_url=False):
            field = '.'.join(str(part) for part in error['loc'])
            kind = error['type']
            context = error.get('ctx', {})
            if kind == 'missing':
                hint = '补充此必填字段'
            elif kind in ('string_too_long', 'too_long'):
                hint = f"缩短至不超过 {context.get('max_length', '?')} 个字符或条目；保留原文供核对"
            elif kind in ('string_too_short', 'too_short'):
                hint = f"至少提供 {context.get('min_length', 1)} 个字符或条目"
            elif kind == 'literal_error':
                hint = '使用工具 schema 中的合法枚举值'
            elif field.endswith('due_at'):
                hint = '使用有效的 YYYY-MM-DD 或 YYYY-MM-DDTHH:MM；没有明确日期则留空'
            else:
                hint = '检查此字段的类型及工具 schema 中的约束'
            errors.append({'field': field or '$', 'type': kind, 'hint': hint})
    else:
        errors.append({'field': '$', 'type': 'invalid_output', 'hint': '返回一个完整的工具决策，参数须符合工具 schema'})
    return {'code': 'TOOL_ARGUMENT_INVALID' if tool else 'MODEL_DECISION_INVALID',
            'tool': tool, 'error': '输出校验失败，请按字段修正', 'errors': errors,
            'guidance': '保留正确字段，只修正所列错误；尚未执行创建，不要声称成功'}


def editable_todo_arguments(tool: str, arguments: dict) -> dict | None:
    """Keep raw draft values, including invalid/long ones; never truncate silently."""
    if tool not in ('create_todo', 'create_todos') or not isinstance(arguments, dict):
        return None
    rows = arguments.get('items') if tool == 'create_todos' else [arguments]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 12:
        return None
    fields = {'title': '', 'notes': '', 'due_at': None, 'priority': 'normal', 'repeat': 'none'}
    items = []
    for row in rows:
        if not isinstance(row, dict) or row.get('attachments'):
            return None
        item = {key: deepcopy(row.get(key, default)) for key, default in fields.items()}
        if any(not isinstance(value, str) and not (key == 'due_at' and value is None)
               for key, value in item.items()):
            return None
        for key in ('priority_mode','priority_reason','time_points','alarm_enabled'):
            if key in row:item[key]=deepcopy(row[key])
        items.append(item)
    result = {'items': items} if tool == 'create_todos' else items[0]
    if 'attach_current_files' in arguments:
        if not isinstance(arguments['attach_current_files'], bool):
            return None
        result['attach_current_files'] = arguments['attach_current_files']
    return result

"""Server-side automatic workflow policy; unknown mutations stay reviewable."""
import re
from urllib.parse import unquote

AUTOMATIC = {
    'create_todo', 'create_todos', 'write_memory', 'complete_todo',
    'prepare_ppt', 'prepare_resume', 'export_resume', 'start_job', 'start_interview',
    'save_skill', 'create_document',
    'draft_diet_meal',
}
NETWORK = {'web_search', 'read_webpage', 'query_ai_news'}
SENSITIVE = re.compile(
    r'(?<!\d)1[3-9]\d{9}(?!\d)|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|'
    r'(?<!\d)\d{17}[\dXx](?!\d)|(?:api[_-]?key|password|token|secret|密码|密钥)\s*[=:：]\s*\S+', re.I)


def automatic(task):
    return task.get('input', {}).get('permission') == 'automatic'


def explicit_public_query(task, outbound):
    """Recognize exact public search words supplied in the current instruction.

    This only disambiguates that instruction as a source. Sensitive values,
    long queries, previous memories and file excerpts still require review.
    """
    text = task.get('input', {}).get('text', '')
    if not re.search(r'公开|官方|\bofficial\b|\bpublic\b', text, re.I):
        return False
    normalize = lambda value: re.sub(r'\s+', '', value.strip(' \t"\'“”「」')).casefold()
    clauses = re.findall(r'(?:搜索|查询|检索|\bsearch(?:\s+for)?\b|\blook\s+up\b)\s*[:：]?\s*([^，。；！？\n,;!?]+)', text, re.I)
    return any(normalize(clause) == normalize(outbound) for clause in clauses)


def network_review(task, name, args):
    from . import server_mode
    if name in ('prepare_resume', 'start_job') and args.get('research'):
        name, args = 'web_search', {'query': args.get('title', '')}
    if name not in NETWORK:
        return ''
    if task.get('external_risks'):
        return '外部内容包含可疑指令，请核对联网目标和发送的内容'
    outbound = unquote(str(args.get('query', args.get('url', ''))))
    if SENSITIVE.search(outbound):
        return '联网内容包含联系方式、身份标识或凭据，请核对实际发送内容后授权'
    if len(outbound) > 120 or '\n' in outbound:
        return '联网内容较长，可能包含私人原文，请缩减关键词或确认本次外发'
    authorized_query = explicit_public_query(task, outbound) if name == 'web_search' else False
    if server_mode.enabled() and not authorized_query:
        return '共享服务需要确认联网目标和参数，避免将私人资料发往外部站点'
    current_request = task.get('input', {}).get('text', '')
    private = []
    for source in [*task.get('sources', {}).values(), *task.get('memory_sources', {}).values()]:
        if authorized_query and source.get('kind') == 'user_message' and source.get('text') == current_request:
            continue
        private.append(source.get('text', ''))
    for item in task.get('observations', []):
        if item['tool'] in ('parse_document', 'read_attachment', 'read_image', 'read_file', 'search_knowledge'):
            value = item.get('result', {})
            if isinstance(value, dict):
                private.append(value.get('text', ''))
                private += [v.get('text', '') for v in value.get('items', [])]
    compact = re.sub(r'\s+', '', outbound)
    if len(compact) >= 16 and any(compact in re.sub(r'\s+', '', text) for text in private if text):
        return '拟发送内容与个人记忆或文件原文重合，请确认本次外发'
    return ''


def approval_reason(registry, task, name, args):
    from .memory.categories import proposal
    if proposal(name, args):
        return '需要新建记忆分类，请用户同意后再创建；拒绝则保存到未分类'
    privacy = network_review(task, name, args)
    if privacy:
        return privacy
    spec = registry.get(name)
    if task.get('external_risks') and spec.permission != 'read':
        return '外部资料包含疑似覆盖指令、外发凭据或绕过确认的内容；请核对本次操作参数后决定是否执行'
    if spec.permission in ('read', 'memory'):
        return ''
    if automatic(task):
        if name in AUTOMATIC:
            return ''
        # Only new artifacts inside this task's workspace may be written silently.
        if name in ('write_file', 'make_directory'):
            from .general_tools import safe_path, workspace
            target = safe_path(args['path'], task)
            if target.is_relative_to(workspace(task).resolve()) and not target.exists():
                return ''
    return '此操作涉及已有数据变更、文件覆盖或本机代码执行，请确认后执行'

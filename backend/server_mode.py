"""Opt-in LAN deployment policy. Desktop defaults remain unchanged."""
import os
import time
import threading
from urllib.parse import urlsplit

from fastapi import HTTPException


def enabled():
    return os.getenv('PM_SERVER_MODE') == '1'


def origins():
    return {v.strip().rstrip('/') for v in os.getenv('PM_SERVER_ORIGINS', '').split(',') if v.strip()}


def hosts():
    return {urlsplit(v).netloc.lower() for v in origins()}

def validate_configuration():
    if not enabled():return
    if not origins():raise ValueError('局域网模式必须配置 PM_SERVER_ORIGINS')
    if os.getenv('PM_CLOUD_SCHEDULER')=='1':
        if os.getenv('PM_ENCRYPTED_STATE') == '1':
            from pathlib import Path
            from .cloud_snapshot import check_volume
            check_volume(Path('/state'))
        from .secret_protection import _cloud_crypt
        _cloud_crypt(b'')  # Fail startup before accepting model keys if the master key is unavailable.
    values=list(origins())+[v.strip() for v in os.getenv('PM_MODEL_ORIGINS','https://api.deepseek.com,https://api.siliconflow.cn,https://api.openai.com').split(',') if v.strip()]
    for value in values:
        try:
            parsed=urlsplit(value);port=parsed.port
        except ValueError:raise ValueError('服务或模型允许地址格式无效') from None
        if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ('','/') or parsed.query or parsed.fragment or '*' in value:
            raise ValueError('服务和模型允许地址须为明确的HTTPS来源，不含凭据、路径、查询或通配符')


SESSION_SECONDS = 86400
_attempts = {}
_lock = threading.Lock()


def auth_attempt(request):
    """Bound password work per source IP; never trust forwarded client headers."""
    if not enabled():
        return
    key = request.client.host if request.client else 'unknown'
    now = time.monotonic()
    with _lock:
        for old in list(_attempts):
            if not _attempts[old] or now - _attempts[old][-1] > 300:
                del _attempts[old]
        hits = [t for t in _attempts.get(key, []) if now - t < 300]
        if len(hits) >= 30 or (key not in _attempts and len(_attempts) >= 10000):
            raise HTTPException(429, '登录尝试过于频繁，请五分钟后重试')
        _attempts[key] = hits + [now]


def local_only():
    if enabled():
        raise HTTPException(403, '局域网模式不允许操作服务器目录或执行本机代码')


def model_url(url):
    if not enabled():
        return
    parsed = urlsplit(url)
    allowed = {v.strip().rstrip('/') for v in os.getenv('PM_MODEL_ORIGINS',
               'https://api.deepseek.com,https://api.siliconflow.cn,https://api.openai.com').split(',')}
    origin = parsed.scheme + '://' + parsed.netloc
    if parsed.scheme != 'https' or parsed.username or parsed.password or origin not in allowed:
        raise ValueError('该模型地址未获服务器允许，请联系服务器管理员配置 PM_MODEL_ORIGINS')


def task_access(task):
    space = (task.get('input') or {}).get('team_space', '')
    if space:
        from .collaboration import access
        access(space)


BLOCKED_TOOLS = {'run_script', 'run_python', 'run_powershell', 'read_skill_file',
                 'list_files', 'list_directory', 'search_files', 'search_text', 'read_file',
                 'write_file', 'edit_file', 'copy_file', 'move_file', 'make_directory'}
TEAM_TOOLS = {'search_team', 'read_team_document', 'finish', 'request_input', 'date_calculate'}


def visible_tool(name, task=None):
    if enabled() and name in BLOCKED_TOOLS:
        return False
    if (task or {}).get('input', {}).get('team_space'):
        return name in TEAM_TOOLS
    return name not in {'search_team', 'read_team_document'}


def tool_allowed(task, name):
    if task.get('input', {}).get('team_space') and name not in TEAM_TOOLS:
        raise HTTPException(403, '团队问答只读取当前共享空间，请在个人对话中执行个人操作')
    # Deliberately disallow generic filesystem/code tools on the shared host.
    # Ordinary attachment, web, memory, todo and document tools remain available.
    if enabled() and name in BLOCKED_TOOLS:
        raise HTTPException(403, '共享服务器仅支持专用资料工具，不开放本机文件和代码执行')
    task_access(task)

"""General purpose tools; file grants belong to the human, never the model."""
from __future__ import annotations

import asyncio
import calendar
import difflib
import hashlib
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import zipfile
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin, urlsplit, quote
from uuid import uuid4
from xml.etree import ElementTree as ET

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .config import config
from .runtime_paths import DATA_DIR
from .tool_registry import ToolSpec

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 20 * 1024 * 1024
TEXT_PAGE = 12000
SKIP_DIRS = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', '.PsnMory'}
TEXT_EXTENSIONS = {'.txt', '.md', '.markdown', '.csv', '.json', '.jsonl', '.yaml', '.yml',
                   '.toml', '.ini', '.py', '.js', '.ts', '.tsx', '.jsx', '.html', '.css',
                   '.xml', '.sql', '.ps1', '.bat', '.sh', '.log', '.tex', '.rst', '.svg'}


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class SearchInput(Input):
    query: str = Field(min_length=1, max_length=400, description='搜索关键词；仅发送这个字段给搜索引擎')
    limit: int = Field(default=5, ge=1, le=10)


class WebInput(Input):
    url: str = Field(min_length=1, max_length=2000, description='公开HTTP/HTTPS网页地址')
    offset: int = Field(default=0, ge=0)


class PathInput(Input):
    path: str = Field(min_length=1, max_length=1000, description='授权目录内的路径；相对路径基于项目目录')


class ListInput(Input):
    path: str = Field(default='.', max_length=1000)
    pattern: str = Field(default='*', max_length=150, description='文件名通配符，如 *.py')
    recursive: bool = False
    offset: int = Field(default=0, ge=0)


class FindInput(ListInput):
    query: str = Field(min_length=1, max_length=300, description='字面文本，不执行正则表达式')


class ReadInput(PathInput):
    offset: int = Field(default=0, ge=0)


class WriteInput(PathInput):
    content: str = Field(max_length=200000, description='完整UTF-8文本；新建或替换现有文本文件')


class EditInput(PathInput):
    old_text: str = Field(min_length=1, max_length=100000)
    new_text: str = Field(max_length=100000)
    replace_all: bool = False


class TransferInput(PathInput):
    destination: str = Field(min_length=1, max_length=1000, description='完整目标文件路径；禁止覆盖现有文件')


class DocumentInput(Input):
    query: str = Field(default='',max_length=200,description='可选关键词；长通知优先按报名/截止/时间等定位，空格分隔匹配任一关键词；只返回命中附近片段，不代表全文已读')
    resource_id: str = Field(default='',max_length=32,description='文件资料中的统一文件编号；与path、file_id三选一')
    path: str = Field(default='', max_length=1000)
    file_id: str = Field(default='', max_length=32, description='当前账号附件ID；与path二选一')
    offset: int = Field(default=0, ge=0)

    @model_validator(mode='after')
    def one_source(self):
        if sum(bool(value) for value in (self.path,self.file_id,self.resource_id)) != 1:
            raise ValueError('path、file_id和resource_id必须且只能填写一个')
        return self


class PythonInput(Input):
    code: str = Field(min_length=1, max_length=30000, description='待用户确认后执行的Python源码')
    args: list[str] = Field(default_factory=list, max_length=20)
    cwd: str = Field(default='', max_length=1000, description='留空使用任务输出目录；否则必须为授权目录')
    timeout: int = Field(default=120, ge=1, le=300)


class ShellInput(Input):
    command: str = Field(min_length=1, max_length=30000, description='待用户确认的完整PowerShell命令')
    cwd: str = Field(default='', max_length=1000)
    timeout: int = Field(default=120, ge=1, le=300)


class DateInput(Input):
    operation: Literal['now', 'add', 'difference', 'workdays'] = 'now'
    start: str = Field(default='', description='ISO日期/时间；留空使用当前时间')
    end: str = Field(default='', description='difference/workdays使用，区间为[start,end)')
    amount: int = Field(default=0, ge=-100000, le=100000)
    unit: Literal['days', 'hours', 'minutes', 'weeks', 'months', 'years', 'workdays'] = 'days'
    utc_offset: int = Field(default=8, ge=-12, le=14, description='UTC小时偏移，默认北京时间')
    holidays: list[date] = Field(default_factory=list, max_length=500, description='用户提供的休息日')
    working_dates: list[date] = Field(default_factory=list, max_length=500, description='用户提供的补班日')


def workspace(task):
    if not re.fullmatch(r'[a-f0-9]{32}', task['id']):
        raise ValueError('任务编号无效')
    return DATA_DIR / 'agents' / 'artifacts' / task['id'] / 'workspace'


def roots(task=None):
    from . import server_mode
    if server_mode.enabled():
        return [workspace(task).resolve()] if task else []
    approved = config.settings.get('agent_tools', {}).get('allowed_directories', [])
    result = [PROJECT_ROOT.resolve(), *(Path(p).resolve() for p in approved if Path(p).is_dir())]
    if task:
        result.append(workspace(task).resolve())
    return list(dict.fromkeys(result))


def grants():
    from . import server_mode
    if server_mode.enabled():
        return {'project_directory': '', 'allowed_directories': [],
                'note': '局域网模式使用个人附件与共享资料，不开放服务器目录或代码执行。'}
    return {'project_directory': str(PROJECT_ROOT.resolve()),
            'allowed_directories': config.settings.get('agent_tools', {}).get('allowed_directories', []),
            'note': '文件工具限授权目录；程序内部数据和凭据除外。执行代码使用本机用户权限。'}


def save_grants(directories):
    from .server_mode import local_only
    local_only()
    values = []
    for raw in directories:
        path = Path(raw)
        if not path.is_absolute() or raw.startswith(('\\\\', '//')) or not path.is_dir():
            raise ValueError('请填写已存在的本机绝对目录：' + raw[:200])
        values.append(str(path.resolve()))
    config.update({'agent_tools': {'allowed_directories': list(dict.fromkeys(values))}})
    return grants()


def safe_path(raw, task=None):
    if not raw or '\x00' in raw or raw.startswith(('\\\\', '//')):
        raise ValueError('请输入本机授权目录内的路径')
    path = Path(raw)
    if os.name == 'nt' and (':' in raw[2:] or (path.drive and not path.is_absolute())):
        raise ValueError('不支持驱动器相对路径或备用数据流')
    path = (path if path.is_absolute() else PROJECT_ROOT / path).resolve()
    if not any(path.is_relative_to(root) for root in roots(task)):
        raise ValueError('路径不在授权目录内，请由用户在「工具与目录」中添加授权')
    # Private application data has its own account-aware tools. General file tools
    # must not expose another profile or edit settings to grant themselves access.
    from . import runtime_paths
    private = [runtime_paths.ROOT_DATA_DIR.resolve(), (PROJECT_ROOT / 'backend' / 'data').resolve()]
    own = workspace(task).resolve() if task else None
    if any(path.is_relative_to(root) for root in private) and not (own and path.is_relative_to(own)):
        raise ValueError('应用内部数据请使用记忆、附件、待办等专用工具')
    if any(part.casefold() in {p.casefold() for p in SKIP_DIRS} for part in path.parts) or path.name.lower().startswith('.env') or path.suffix.lower() in ('.pem', '.key', '.pfx'):
        raise ValueError('该路径属于依赖、内部目录或凭据文件')
    if os.name == 'nt' and any(p.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))} for p in path.parts[1:]):
        raise ValueError('不支持设备路径')
    return path


def read_bytes(path):
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError('文件不存在或超过20MB，请拆分后重试')
    with path.open('rb') as source:
        raw = source.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('文件超过20MB')
    return raw


def decode_text(raw):
    for encoding in ('utf-8-sig', 'utf-16', 'gb18030'):
        try:
            text = raw.decode(encoding)
            if '\x00' not in text:
                return text
        except UnicodeError:
            pass
    raise ValueError('不是支持的文本编码，请使用文档解析工具')


def page(text, offset):
    return {'text': text[offset:offset + TEXT_PAGE], 'total_chars': len(text), 'offset': offset,
            'next_offset': offset + TEXT_PAGE if offset + TEXT_PAGE < len(text) else None}


def file_state(path):
    if not path.exists():
        return {'exists': False}
    if path.is_dir():
        return {'exists': True, 'directory': True}
    return {'exists': True, 'sha256': hashlib.sha256(read_bytes(path)).hexdigest(),
            'mtime_ns': path.stat().st_mtime_ns}


FILE_WRITES = {'write_file', 'edit_file', 'copy_file', 'move_file', 'make_directory'}


def prepare_change(task, tool, args):
    """Persist reviewed preconditions; execution must still match this snapshot."""
    if tool not in FILE_WRITES:
        return None
    path = safe_path(args['path'], task)
    args['path'] = str(path)
    state = {str(path): file_state(path)}
    preview = {'operation': tool, 'path': str(path)}
    if tool == 'make_directory':
        if path.exists():
            raise ValueError('目录或文件已存在')
    elif tool in ('copy_file', 'move_file'):
        read_bytes(path)
        target = safe_path(args['destination'], task)
        args['destination'] = str(target)
        if target.exists() or not target.parent.is_dir():
            raise ValueError('目标已存在或父目录不存在；请先创建目录')
        state[str(target)] = file_state(target)
        preview.update(destination=str(target), bytes=path.stat().st_size)
    else:
        if not path.parent.is_dir():
            raise ValueError('父目录不存在，请先创建目录')
        before = decode_text(read_bytes(path)) if path.exists() else ''
        if tool == 'edit_file':
            count = before.count(args['old_text'])
            if not count or (count != 1 and not args['replace_all']):
                raise ValueError('替换文本未找到或不唯一，请重新读取并指定精确文本')
            after = before.replace(args['old_text'], args['new_text'], -1 if args['replace_all'] else 1)
        else:
            after = args['content']
        diff = '\n'.join(difflib.unified_diff(before.splitlines(), after.splitlines(),
                            fromfile=str(path), tofile=str(path), lineterm=''))
        preview.update(diff=diff[:50000], diff_truncated=len(diff) > 50000,
                       before_chars=len(before), after_chars=len(after), creates_file=not path.exists())
    args['_expected'] = state
    return preview


def apply_change(task, tool, args):
    expected = args.get('_expected')
    if not expected:
        raise ValueError('缺少文件变更确认，请重新规划并展示修改')
    for raw, state in expected.items():
        current = safe_path(raw, task)
        if str(current) != raw or file_state(current) != state:
            raise ValueError('文件在确认期间发生变化，请重新读取并再次确认')
    path = safe_path(args['path'], task)
    if tool == 'make_directory':
        # mkdir intentionally does not implicitly create unreviewed ancestors.
        path.mkdir()
    elif tool in ('copy_file', 'move_file'):
        target = safe_path(args['destination'], task)
        with target.open('xb') as output:
            output.write(read_bytes(path))
        if tool == 'move_file':
            path.unlink()
        path = target
    else:
        text = args.get('content', '')
        if tool == 'edit_file':
            text = decode_text(read_bytes(path)).replace(args['old_text'], args['new_text'], -1 if args['replace_all'] else 1)
        # Sibling temporary file and atomic replacement prevent partial text writes.
        descriptor, temporary = tempfile.mkstemp(prefix='.agent-', dir=path.parent)
        try:
            with os.fdopen(descriptor, 'w', encoding='utf-8', newline='') as output:
                output.write(text)
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
    return {'path': str(path), 'operation': tool, **file_state(path)}


def walk_files(task, args):
    import fnmatch
    base = safe_path(args['path'], task)
    if not base.is_dir():
        raise ValueError('请选择一个目录')
    examined = 0
    for folder, directories, files in os.walk(base, followlinks=False):
        directories.sort(); files.sort()
        for name in directories[:]:
            try:
                safe_path(str(Path(folder) / name), task)
            except ValueError:
                directories.remove(name)
        for name in [*directories, *files]:
            examined += 1
            if examined > 10000:
                return
            if not fnmatch.fnmatch(name.lower(), args['pattern'].lower()):
                continue
            try:
                path = safe_path(str(Path(folder) / name), task)
            except ValueError:
                continue
            yield path
        if not args['recursive']:
            return


def list_or_search(task, args, search=False):
    results = []; skipped = 0
    for path in walk_files(task, args):
        matches = []
        if search:
            if not path.is_file() or path.suffix.lower() not in TEXT_EXTENSIONS or path.stat().st_size > 1024 * 1024:
                continue
            try:
                for index, line in enumerate(decode_text(read_bytes(path)).splitlines(), 1):
                    if args['query'].casefold() in line.casefold():
                        matches.append({'line': index, 'text': line[:400]})
                    if len(matches) >= 5:
                        break
            except (ValueError, OSError):
                continue
            if not matches:
                continue
        if skipped < args['offset']:
            skipped += 1; continue
        if len(results) == 100:
            return {'items': results, 'next_offset': args['offset'] + 100,
                    'note': '每次最多扫描10000个条目，大目录请缩小路径或文件名范围'}
        results.append({'path': str(path), 'directory': path.is_dir(),
                        **({'matches': matches} if search else {})})
    return {'items': results, 'next_offset': None,
            'note': '每次最多扫描10000个条目，大目录请缩小路径或文件名范围'}


def extract_document(path):
    raw = read_bytes(path)
    suffix = path.suffix.lower()
    if suffix in ('.docx', '.xlsx', '.xlsm', '.pptx'):
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            members = package.infolist()
            if len(members) > 3000 or sum(m.file_size for m in members) > 100 * 1024 * 1024:
                raise ValueError('文档解压内容过大，请拆分后重试')
            if suffix == '.pptx':
                slides = sorted((n for n in package.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml', n)),
                                key=lambda n: int(re.search(r'slide(\d+)\.xml', n).group(1)))
                parts = []
                for index, name in enumerate(slides, 1):
                    data = package.read(name)
                    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
                        raise ValueError('文档XML格式不受支持')
                    tree = ET.fromstring(data)
                    parts.append(f'## 幻灯片 {index}\n' + '\n'.join(t.text or '' for t in tree.iter() if t.tag.endswith('}t')))
                return '\n\n'.join(parts)
    if suffix in ('.pdf', '.docx', '.xlsx', '.xlsm', '.csv'):
        from .api.importer import _extract_text_bytes
        return _extract_text_bytes(path.name, raw)
    if suffix in TEXT_EXTENSIONS:
        return decode_text(raw)
    raise ValueError('支持PDF、DOCX、XLSX/XLSM、PPTX、CSV和文本；旧版DOC/XLS/PPT请先转换')


class WebText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0; self.in_title = False; self.parts = []; self.title = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript', 'svg'):
            self.skip += 1
        if tag == 'title':
            self.in_title = True

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript', 'svg') and self.skip:
            self.skip -= 1
        if tag == 'title':
            self.in_title = False

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())
            if self.in_title:
                self.title.append(data.strip())


async def public_url(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('仅支持无账号凭据的公开HTTP/HTTPS网页')
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    if port not in (80, 443):
        raise ValueError('仅支持标准网页端口')
    addresses = await asyncio.to_thread(socket.getaddrinfo, parsed.hostname, port, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError('网页工具不能访问本机、内网或保留地址')
    return next((a[4][0] for a in addresses if a[0] == socket.AF_INET), addresses[0][4][0])


async def fetch_public(url):
    async with httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False,
                                 limits=httpx.Limits(max_keepalive_connections=0)) as client:
        for _ in range(6):
            address = await public_url(url)
            original = httpx.URL(url)
            # Connect to the validated numeric address, avoiding a second DNS
            # lookup. Preserve Host and TLS SNI/certificate verification.
            pinned = original.copy_with(host=address)
            async with client.stream('GET', pinned, headers={'User-Agent': 'PersonalMemory/1.0 public-reader',
                    'Host': original.netloc.decode('ascii')}, extensions={'sni_hostname': original.host}) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.headers.get('location', ''))
                    continue
                response.raise_for_status()
                content_type = response.headers.get('content-type', '').lower()
                if not any(t in content_type for t in ('text/', 'xml', 'json')):
                    raise ValueError('链接不是文本网页；文档请先下载后解析')
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 2 * 1024 * 1024:
                        raise ValueError('网页超过2MB，请选择更具体的正文链接')
                return str(original), bytes(raw), response.encoding or 'utf-8', content_type
    raise ValueError('网页重定向次数过多')


async def web_search(args):
    from urllib.parse import urlencode
    failures = []
    for host in ('https://cn.bing.com/search', 'https://www.bing.com/search'):
        try:
            _, raw, encoding, _ = await fetch_public(host + '?' + urlencode({'q': args['query'], 'format': 'rss'}))
            if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
                raise ValueError('搜索服务未返回RSS')
            root = ET.fromstring(raw)
            if root.tag != 'rss':
                raise ValueError('搜索服务格式无效')
            items = []
            for item in root.findall('./channel/item'):
                url = item.findtext('link') or ''
                if urlsplit(url).scheme not in ('http', 'https'):
                    continue
                parser = WebText(); parser.feed(item.findtext('description') or '')
                items.append({'title': (item.findtext('title') or '')[:300], 'url': url,
                              'snippet': '\n'.join(parser.parts)[:1500],
                              'published_at': item.findtext('pubDate') or '', 'page_fetched': False})
                if len(items) >= args['limit']:
                    break
            return {'query': args['query'], 'provider': 'Bing RSS', 'items': items,
                    'fetched_at': datetime.now(timezone.utc).isoformat(),
                    'note': '公开搜索无需额外Key；摘要不代表已读取原文，发布时间以原文核实'}
        except (httpx.HTTPError, ValueError, OSError, ET.ParseError) as exc:
            failures.append(type(exc).__name__)
    raise ValueError('免Key搜索服务暂不可用，请稍后重试或让用户提供网页链接（' + ', '.join(failures) + '）')


def date_calculate(args):
    tz = timezone(timedelta(hours=args['utc_offset']))
    def parse(value):
        dt = datetime.fromisoformat(value) if value else datetime.now(tz)
        return dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)
    start = parse(args['start']); operation = args['operation']
    holidays = {date.fromisoformat(str(d)) for d in args['holidays']}
    working = {date.fromisoformat(str(d)) for d in args['working_dates']}
    def is_workday(d):
        return d in working or (d.weekday() < 5 and d not in holidays)
    result = {'timezone': f'UTC{args["utc_offset"]:+d}',
              'calendar_note': '工作日默认周一至周五，仅叠加用户提供的休息日/补班日，不内置法定节假日'}
    if operation == 'now':
        result['datetime'] = start.isoformat(); result['weekday'] = start.isoweekday()
    elif operation in ('difference', 'workdays'):
        if not args['end']:
            raise ValueError('需要end日期')
        end = parse(args['end'])
        if abs((end - start).days) > 36600:
            raise ValueError('日期区间不能超过100年')
        if operation == 'difference':
            result.update(seconds=(end-start).total_seconds(), days=(end-start).total_seconds()/86400)
        else:
            a, b = sorted((start.date(), end.date()))
            count = sum(is_workday(a + timedelta(days=n)) for n in range((b-a).days))
            result.update(workdays=count if end >= start else -count, interval='[start,end)')
    else:
        n = args['amount']; unit = args['unit']
        if unit in ('months', 'years'):
            month = start.year * 12 + start.month - 1 + n * (12 if unit == 'years' else 1)
            year, month = divmod(month, 12); month += 1
            end = start.replace(year=year, month=month, day=min(start.day, calendar.monthrange(year, month)[1]))
        elif unit == 'workdays':
            end = start
            for _ in range(abs(n)):
                end += timedelta(days=1 if n >= 0 else -1)
                while not is_workday(end.date()):
                    end += timedelta(days=1 if n >= 0 else -1)
        else:
            end = start + timedelta(**{unit: n})
        result.update(start=start.isoformat(), datetime=end.isoformat(), weekday=end.isoweekday())
    return result


def collect_outputs(task):
    base = workspace(task); outputs = []
    if not base.is_dir():
        return outputs
    resolved_base = base.resolve()
    seen = {resolved_base}
    for folder, dirs, files in os.walk(base, followlinks=False):
        for name in dirs[:]:
            try:
                resolved = safe_path(str(Path(folder) / name), task)
                if resolved in seen or not resolved.is_relative_to(resolved_base) or len(seen) >= 10000:
                    dirs.remove(name)
                else:
                    seen.add(resolved)
            except (ValueError, OSError):
                dirs.remove(name)
        for name in files:
            path = Path(folder) / name
            try:
                resolved = safe_path(str(path), task)
                if not resolved.is_relative_to(base.resolve()) or not resolved.is_file():
                    continue
            except (ValueError, OSError):
                continue
            relative = path.relative_to(base).as_posix()
            outputs.append({'name': relative, 'download': f'/api/conversation-agent/tasks/{task["id"]}/outputs/{quote(relative)}'})
            if len(outputs) >= 100:
                break
        if len(outputs) >= 100:
            break
    task['script_files'] = [o['name'] for o in outputs]
    return outputs


async def run_code(task, tool, args):
    from .conversation_agent import terminate
    base = workspace(task); base.mkdir(parents=True, exist_ok=True)
    cwd = safe_path(args['cwd'], task) if args['cwd'] else base
    if not cwd.is_dir():
        raise ValueError('执行目录不存在')
    scripts = base.parent / 'executions'; scripts.mkdir(exist_ok=True)
    identity = uuid4().hex
    script = scripts / (identity + ('.py' if tool == 'run_python' else '.ps1'))
    if tool == 'run_python':
        script.write_text(args['code'], encoding='utf-8')
        command = [sys.executable, str(script), *args['args']]
        if getattr(sys, 'frozen', False):
            command = [sys.executable, '--run-skill-python', str(script), '--script-log', str(scripts / (identity + '-worker.log')), '--', *args['args']]
    else:
        executable = shutil.which('pwsh') or shutil.which('powershell')
        if not executable:
            raise ValueError('本机没有可用的PowerShell')
        script.write_text("$ErrorActionPreference='Stop'\n$PSNativeCommandUseErrorActionPreference=$true\n[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new()\n" + args['command'] + '\nif (-not $?) { exit 1 }\nif ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\n', encoding='utf-8-sig')
        command = [executable, '-NoProfile', '-NonInteractive', '-File', str(script)]
    env = {k:v for k,v in os.environ.items() if not any(s in k.upper() for s in ('API_KEY','TOKEN','PASSWORD','SECRET'))}
    env.update(PYTHONIOENCODING='utf-8', PSNMORY_WORKSPACE=str(base), PSNMORY_PROJECT=str(PROJECT_ROOT))
    from .api.attachments import find_file
    inputs = [{'name': a['filename'], 'path': str(p)} for a in task.get('input', {}).get('attachments', []) if (p := find_file(a['file_id']))]
    env['PSNMORY_INPUT_FILES'] = json.dumps(inputs, ensure_ascii=False)
    logfile = scripts / (identity + '.log')
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
    failure = ''
    with logfile.open('wb') as output:
        process = await asyncio.create_subprocess_exec(*command, cwd=cwd, env=env, stdout=output, stderr=output, **options)
        waiter = asyncio.create_task(process.wait())
        try:
            deadline = asyncio.get_running_loop().time() + args['timeout']
            while process.returncode is None:
                if asyncio.get_running_loop().time() > deadline or logfile.stat().st_size > 1024 * 1024:
                    failure = '本次执行达到时间或输出上限，进程已停止'
                    await terminate(process); break
                try:
                    await asyncio.wait_for(asyncio.shield(waiter), .2)
                except asyncio.TimeoutError:
                    pass
        except BaseException:
            await terminate(process); raise
        finally:
            await waiter
    with logfile.open('rb') as output:
        text = output.read(32000).decode('utf-8', errors='replace')
    for getter in (config.get_llm_cfg, config.get_embed_cfg, config.get_image_gen_cfg, config.get_vision_cfg):
        secret = getter().get('api_key')
        if secret:
            text = text.replace(secret, '[已隐藏密钥]')
    result = {'exit_code': process.returncode, 'output': text, 'output_truncated': logfile.stat().st_size > 32000,
              'cwd': str(cwd), 'workspace': str(base), 'outputs': collect_outputs(task),
              'note': '当前系统用户权限；工作目录不是操作系统沙箱'}
    if failure or process.returncode:
        result.update(error=failure or '执行返回非零退出码，请观察输出并修正', may_have_written=True)
    return result


async def execute(task, tool, args, *, read_limit=8000):
    if tool in FILE_WRITES:
        result = await asyncio.to_thread(apply_change, task, tool, args)
        result['outputs'] = collect_outputs(task)
        return result
    if tool in ('list_files', 'search_files'):
        return await asyncio.to_thread(list_or_search, task, args, tool == 'search_files')
    if tool == 'read_file':
        path = safe_path(args['path'], task)
        if path.suffix.lower() not in TEXT_EXTENSIONS and path.suffix:
            raise ValueError('请使用parse_document解析该格式')
        return await execute(task,'parse_document',DocumentInput(path=str(path),offset=args['offset']).model_dump())
    if tool == 'parse_document':
        from . import file_resources
        resource = None
        if args.get('resource_id'):
            from . import file_resources
            resource = file_resources.get(args['resource_id'])
            if file_resources.status(resource) != 'available':
                raise ValueError('文件已变化或不可用，请重新查找后读取')
            path = file_resources.resolve(resource)
        elif args['file_id']:
            from .api.attachments import find_file
            path = find_file(args['file_id'])
            if path is None:
                raise ValueError('当前账号中没有这个附件')
        else:
            path = safe_path(args['path'], task)
        if resource is None:
            resource = (file_resources.register_attachment(args['file_id'],path=path) if args['file_id']
                        else file_resources.register_path(task,path))
        from . import document_evidence, file_metadata
        if path.suffix.lower() in file_metadata.IMAGE_SUFFIXES:
            from .agent_images import read_resource
            if not resource or args.get('path'):
                raise ValueError('读图请使用已上传的图片附件编号')
            return await read_resource(task, resource, args['offset'])
        document = await asyncio.to_thread(document_evidence.extract,path)
        if args.get('query'):
            terms=[t.casefold() for t in re.split(r'[\s,，/|]+',args['query']) if t][:8]
            found=next((s for s in document['segments'] if s['end']>args['offset'] and any(t in document['text'][s['start']:s['end']].casefold() for t in terms)),None)
            if not found:raise ValueError('未找到关键词片段，请调整关键词或使用空query顺序读取')
            args={**args,'offset':max(args['offset'],found['start'])}
        text = document['text']
        if resource and (file_resources.status(resource)!='available' or file_resources.get(resource['id'])['version']!=resource['version']):
            raise ValueError('读取期间文件版本发生变化，请重新查找后读取')
        if not text.strip():
            raise ValueError('没有可抽取的文字，扫描PDF请先将相关页面作为图片上传')
        return {'source': args.get('resource_id') or args['file_id'] or str(path),
                **({'file_id':args['file_id']} if args['file_id'] else {}),
                **({'resource_id':resource['id'],'version':resource['version']} if resource else {}),
                **document_evidence.window(document,args['offset'],limit=read_limit),
                **({'search_note':'仅返回首个关键词命中附近片段；可用next_offset继续，不代表全文已读'} if args.get('query') else {})}
    if tool == 'web_search':
        return await web_search(args)
    if tool == 'read_webpage':
        try:
            url, raw, encoding, kind = await fetch_public(args['url'])
        except httpx.HTTPStatusError as exc:
            raise ValueError(f'网页读取失败：HTTP {exc.response.status_code}') from None
        except httpx.HTTPError:
            raise ValueError('网页连接失败或超时，请检查链接后重试') from None
        text = raw.decode(encoding, errors='replace'); title = ''
        if 'html' in kind:
            parser = WebText(); parser.feed(text); text = '\n'.join(parser.parts); title = ' '.join(parser.title)
        return {'url': url, 'title': title, 'fetched_at': datetime.now(timezone.utc).isoformat(), **page(text, args['offset'])}
    if tool in ('run_python', 'run_powershell'):
        return await run_code(task, tool, args)
    if tool == 'date_calculate':
        return date_calculate(args)
    raise ValueError('未知通用工具')


DEFINITIONS = [
    ('web_search', '搜索公开互联网并返回标题、来源链接、摘要和获取时间；无需额外API Key，摘要需用read_webpage核实', SearchInput, 'read'),
    ('read_webpage', '读取公开网页正文并分段返回；不能访问登录页、本机、内网或执行网页脚本', WebInput, 'read'),
    ('list_files', '列出授权目录中的文件和子目录，支持文件名通配符、递归和分页', ListInput, 'read'),
    ('search_files', '在授权目录的文本文件中查找字面关键词，返回路径、行号及上下文', FindInput, 'read'),
    ('read_file', '分段读取授权目录中的UTF-8、UTF-16或GB18030文本文件', ReadInput, 'read'),
    ('write_file', '新建或替换UTF-8文本文件，执行前展示完整内容及差异并逐次确认', WriteInput, 'confirm'),
    ('edit_file', '精确替换文本片段，默认要求唯一匹配，展示差异后确认', EditInput, 'confirm'),
    ('copy_file', '复制单个文件至尚不存在的目标文件；源和目标均须在授权目录', TransferInput, 'confirm'),
    ('move_file', '移动单个文件至尚不存在的目标文件，执行前确认源和目标', TransferInput, 'confirm'),
    ('make_directory', '创建一个新目录；父目录须已存在，执行前确认', PathInput, 'confirm'),
    ('parse_document', '解析PDF、DOCX、XLSX/XLSM、PPTX、CSV或文本。图片附件可用file_id或resource_id读取画面与文字，优先用read_image', DocumentInput, 'read'),
    ('run_python', '执行Python计算、数据处理或文件转换；显示完整代码供逐次确认，本机用户权限；输出保存到PSNMORY_WORKSPACE可下载', PythonInput, 'execute'),
    ('run_powershell', '执行PowerShell命令；显示完整命令供逐次确认，使用本机用户权限；指定cwd须为授权目录', ShellInput, 'execute'),
    ('date_calculate', '计算当前日期时间、相对日期、时差和工作日；默认UTC+8，工作日仅周一至周五及用户提供的假期/补班', DateInput, 'read'),
]


def register(registry):
    for name, description, schema, permission in DEFINITIONS:
        async def handler(task, args, name=name):
            return await execute(task, name, args)
        registry.register(ToolSpec(name, description, schema, permission, handler))

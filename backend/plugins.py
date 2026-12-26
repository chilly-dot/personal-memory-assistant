"""Per-account plugin activation. Only packages pinned by this release can supply code."""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.routing import BaseRoute, Match

from . import accounts, runtime_paths, server_mode
from .persistence.core_store import atomic_json
from .component_registry import OPTIONAL, BUILTINS, asset_owner

router = APIRouter(prefix='/plugins')
BASE = Path(__file__).resolve().parents[1]
INDEX = BASE/'backend/plugin_catalog.json'
CATALOG = json.loads(INDEX.read_text('utf-8')) if INDEX.exists() else {}
if sys.platform.startswith('linux') and 'linux' in CATALOG.get('ppt', {}):
    CATALOG['ppt'] = CATALOG['ppt']['linux']
LINKS = {'inbox': ('ledger', '允许把选中的消费消息转为记账草稿'),
         'ledger': ('diet', '允许把选中的餐饮支出转为饮食草稿')}
SOURCES = {
    'timeline': {'journal': '显示未归档复盘的日期和标题，不读取复盘正文'},
    'atlas': {'minutes': '在图谱中显示会议标题及其已转为待办的行动项关联'},
    'agenda': {'habits': '在日程中显示习惯名称、计划时间和打卡状态'},
    'minutes': {'inbox': '仅在你选择时，将一条消息整理为纪要，确认保存后标记消息已处理'},
    'weekly': {'inbox': '汇总收到的消息数及其处理进度', 'minutes': '汇总会议次数和行动项进度，不显示会议内容', 'habits': '汇总计划和打卡次数', 'ledger': '汇总已确认收支金额', 'diet': '汇总饮食记录天数和餐次'},
}
OFFICIAL = {
    'quicknotes': ('灵感速记', '随手记录想法，按标签检索或置顶。可选取内容另存到记忆库。',
                   ['管理个人速记和标签', '经确认另存到记忆库'], ['quicknotes']),
    'readinglist': ('稍后阅读', '收集网页链接、阅读进度与摘录，保存时不访问原网站。',
                    ['管理阅读清单和笔记', '经确认另存到记忆库'], ['readinglist']),
    'decisions': ('决策日志', '记录选择与理由，按复查日期回顾结果和经验。',
                  ['管理决策和复查记录', '经确认另存到记忆库'], ['decisions']),
    'priorities': ('今日三件事', '从待办中选择今天最重要的三件事，调整顺序，接续昨天未完成的任务。',
                   ['读取待办标题、日期和进度，保存每日排序', '经确认完成选中的待办'], ['priorities']),
    'focus': ('番茄专注', '为一件事设置专注时间，支持暂停、恢复和回顾已完成的专注记录。',
              ['读取所选待办的标题和状态', '保存计时状态和已完成的专注记录'], ['focus']),
    'playbooks': ('清单模板', '把经常重复的流程保存为模板，选择起始日，核对后批量生成待办。',
                  ['管理当前账号的清单模板', '经确认批量创建待办并检查重复生成'], ['playbooks']),
    'timeline': ('记忆时间轴', '按日期串起记忆、完成的待办和可选的复盘标题，回看重要节点。',
                 ['读取当前账号记忆的标题、标签和日期，无标题时显示正文开头', '读取已完成待办的标题和完成日期'], ['timeline']),
    'expiry': ('到期提醒管家', '跟踪证件、订阅、保修和合同，提前提醒，续期后保留历史。',
               ['查看到期提醒对应的待办', '经确认创建、完成或续期提醒待办'], ['expiry']),
    'journal': ('每日复盘', '记录收获、困难和下一步，按日期回顾，可选将下一步转为待办。',
                ['管理本账号的复盘记录', '按确认将下一步加入待办，查看完成状态'], ['journal']),
    'atlas': ('个人知识图谱', '探索记忆、待办与目标之间的关系，查找两条记录之间的路径。',
              ['读取本账号的记忆、待办、目标及其关联信息'], ['atlas']),
    'minutes': ('智能会议纪要', '整理文字记录，提取决策和行动项，确认后添加待办。',
                ['管理当前账号的会议纪要', '按你的确认创建待办并读取完成状态'], ['minutes']),
    'roadmap': ('长期目标管理', '把目标拆成阶段任务，按时间跟踪进展、延期和下一步。',
                ['读写本账号目标', '查看待办，按你的确认创建和关联阶段任务'], ['roadmap']),
    'filedesk': ('文件智能管家', '检索附件和照片，核对重名、重复内容及待完善的文件名。',
                 ['读取本账号上传的附件、索引及缩略图', '核对文件内容，按确认修改展示名、下载原件'], ['filedesk']),
    'reviewcards': ('学习复习助手', '用问答卡练习回忆，按掌握程度安排下次复习。',
                    ['搜索本账号的记忆，按选择生成独立卡片', '读写复习卡与学习进度'], ['reviewcards']),
    'organizer': ('智能资料归档', '为未分类记忆建议分类，核对后批量归档，支持撤销。',
                  ['查看本账号的未分类记忆与分类目录', '按确认更改记忆分类并保存历史'], ['organizer']),
    'habits': ('习惯打卡', '按星期安排习惯，记录每日进度，查看连续完成次数。',
               ['管理本账号的习惯和打卡记录', '按你的确认添加重复提醒待办'], ['habits']),
    'agenda': ('智能日程', '集中查看待办与关键时间，发现时间冲突，寻找可用时段。',
               ['查看本账号待办和关键时间', '按你的操作新建、改期或完成待办'], ['agenda']),
    'weekly': ('个人周报', '按自然周或过去 7 天回顾待办与记忆，可选汇总消息、会议和生活记录。',
               ['读取本账号的待办和新增记忆数量', '按需导出周报到本机'], ['weekly']),
    'inbox': ('智能消息中心', '从授权通知或粘贴的文字中整理待办、变更和消费线索。',
              ['读取当前账号已同步的通知', '保存消息和处理结果', '读取、创建和更新待办'], ['inbox']),
    'ledger': ('智能记账', '随手记收支，核对账单草稿，跟踪每月预算与支出去向。',
              ['读写当前账号的收支、草稿与月预算', '按你的确认创建每月提醒待办'], ['ledger']),
    'diet': ('饮食记录', '记录餐食、常吃食物、营养目标和体重趋势。',
             ['读写饮食与体重', '读取饮食图片并调用已配置的模型'], ['diet']),
    'career': ('求职工作台', '管理简历和岗位，跟进投递与模拟面试。',
               ['读写简历与求职记录', '检索个人记忆', '创建待办', '使用模型和联网研究'], ['career','resume','job-agent','interview-agent']),
    'ppt': ('学术 PPT', '根据资料生成大纲、演示文稿和预览图。',
            ['读写演示文稿', '读取所选附件和记忆', '使用生成模型与本地渲染程序'], ['ppt']),
}
PATHS = {prefix: pid for pid, spec in OFFICIAL.items() for prefix in spec[3]}
LOCK = threading.RLock()
ROUTERS = {}
READY = set()


def profile():
    owner = runtime_paths.account_id.get()
    if not owner:
        raise HTTPException(401,'请先登录')
    return runtime_paths.ROOT_DATA_DIR/'profiles'/owner/'plugins'


def states():
    if not runtime_paths.account_id.get():
        return {}
    path = profile()/'installed.json'
    return json.loads(path.read_text('utf-8')) if path.is_file() else {}


def save(data):
    path = profile()/'installed.json'
    path.parent.mkdir(parents=True,exist_ok=True)
    atomic_json(path, data)


def package_root(pid):
    return runtime_paths.ROOT_DATA_DIR/'plugin-packages'/pid/CATALOG[pid]['sha256']


def digest(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def valid(pid, row):
    return (pid not in OFFICIAL or (pid in CATALOG and row.get('sha256') == CATALOG[pid]['sha256']
            and (package_root(pid)/'view.html').is_file()))


def enabled(pid, *, agent=False, snapshot=None):
    row = (states() if snapshot is None else snapshot).get(pid)
    return bool(row and row.get('enabled') and (not agent or row.get('agent')) and valid(pid,row))


def require(pid):
    if not enabled(pid):
        raise HTTPException(403,'请先在设置的插件中心安装并启用该插件')
    if pid in OFFICIAL:
        bind(pid)


def bind(pid):
    """Extend only the application's package paths, never Python's global search path."""
    root = package_root(pid)
    with LOCK:
        if root in READY:
            return
        for mod, relative in [('backend','backend'),('backend.api','backend/api'),('backend.pptgen','backend/pptgen')]:
            directory = root/relative
            if directory.is_dir():
                pkg = importlib.import_module(mod)
                if str(directory) not in pkg.__path__:
                    pkg.__path__.insert(0,str(directory))
        importlib.invalidate_caches()
        READY.add(root)


def available(pid):
    if not enabled(pid):
        return False
    bind(pid)
    return True


def agent_plugins():
    active = []
    for pid, row in states().items():
        if pid in OFFICIAL and row.get('enabled') and row.get('agent') and valid(pid,row):
            bind(pid)
            active.append(pid)
    return tuple(sorted(active))


def store_url(pid):
    origin = os.getenv('PM_PLUGIN_STORE_URL','').strip().rstrip('/')
    parsed = urlsplit(origin)
    if (parsed.scheme == 'https' and parsed.hostname and not parsed.username and
            not parsed.password and not parsed.query and not parsed.fragment):
        return origin+'/'+CATALOG[pid]['file']
    return ''


def local_package(pid):
    if pid in BUILTINS:
        bundled = BASE/'backend/builtin_tools'/CATALOG[pid]['file']
        if bundled.is_file():
            return bundled
    if getattr(sys,'frozen',False) or server_mode.enabled():
        return None
    file = BASE/'dist/plugins'/CATALOG[pid]['file']
    return file if file.is_file() else None


def describe(pid, row=None, *, snapshot=None):
    row = row or {}
    official = pid in OFFICIAL
    meta = CATALOG.get(pid,{})
    name, about, permissions = OFFICIAL[pid][:3] if official else (row['name'], row['description'], ['读写本插件的个人清单'])
    source = ('builtin' if pid in BUILTINS and local_package(pid) else
              'online' if store_url(pid) else 'local' if local_package(pid) else '') if meta else ''
    compatible = valid(pid,row) if row else False
    return dict(id=pid,name=name,description=about,permissions=permissions,official=official,
                hidden=bool(row.get('hidden')),
                sources=[dict(id=src, label=label, granted=src in row.get('sources', []),
                              available=enabled(src,snapshot=snapshot)) for src,label in SOURCES.get(pid, {}).items()],
                link_label=LINKS.get(pid, ('',''))[1], share=bool(row.get('share')),
                version=meta.get('version',row.get('version','')),size=meta.get('size',0),
                source=source,installed=bool(row),enabled=bool(compatible and row.get('enabled')),
                outdated=bool(row and not compatible),agent=bool(row.get('agent')))


class Navigation(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    classic: bool = False
    pinned: list[str] = Field(default_factory=list, max_length=3)


def navigation():
    path = profile()/'navigation.json'
    if path.is_file():
        try:
            raw = json.loads(path.read_bytes())
            if isinstance(raw,dict) and isinstance(raw.get('pinned'),list):
                # A grouped entry is only a navigation preference, never an access grant.
                aliases = {pid:group for group,members in OPTIONAL.items() for pid in members}
                pins = (aliases.get(pid,pid) for pid in raw['pinned'] if isinstance(pid,str))
                raw['pinned'] = list(dict.fromkeys(pid for pid in pins if pid in OPTIONAL))
            return Navigation.model_validate(raw)
        except ValueError:
            pass
    return Navigation()


@router.put('/navigation/layout')
def update_navigation(req: Navigation):
    if len(set(req.pinned)) != len(req.pinned) or set(req.pinned) - OPTIONAL.keys():
        raise HTTPException(422, '请选择不同的官方插件')
    with LOCK:
        path = profile()/'navigation.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, req.model_dump())
    return req


@router.get('')
def listing():
    data=states()
    # Keep component IDs stable for old clients and per-component grants.
    return {'plugins':[describe(pid,data.get(pid),snapshot=data) for pid in dict.fromkeys([*OFFICIAL,*data])],
            'navigation':navigation(), 'optional':OPTIONAL}


class Checklist(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    id: str = Field(pattern=r'^ext-[a-z][a-z0-9-]{1,36}$')
    name: str = Field(min_length=1,max_length=16)
    version: str = Field(pattern=r'^\d{1,4}\.\d{1,4}\.\d{1,4}$')
    description: str = Field(min_length=1,max_length=120)
    items: list[str] = Field(min_length=1,max_length=60)


def inspect_package(path):
    if path.stat().st_size <= 65536 and not zipfile.is_zipfile(path):
        try:
            spec = Checklist.model_validate_json(path.read_bytes())
            if any(not 1 <= len(v) <= 100 for v in spec.items) or len(set(spec.items)) != len(spec.items):
                raise ValueError()
        except ValueError:
            raise HTTPException(400,'第三方插件仅支持符合规范的 JSON 清单，不能携带脚本') from None
        return spec.id, spec.model_dump()
    checksum = digest(path)
    for pid, item in CATALOG.items():
        if checksum == item['sha256'] and item['size']==path.stat().st_size:
            return pid, {'sha256':checksum}
    raise HTTPException(400,'插件不属于当前版本的可信发布清单，或文件已损坏')


def unpack(pid,path):
    root = package_root(pid)
    if not root.is_dir():
        root.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as tmp, zipfile.ZipFile(path) as z:
            for info in z.infolist():
                parts = info.filename.split('/')
                if any(v in ('','.','..') or '\\' in v or ':' in v for v in parts):
                    raise HTTPException(400,'无效的插件目录')
                target = Path(tmp).joinpath(*parts)
                target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(info) as src, target.open('xb') as dest:
                    shutil.copyfileobj(src,dest,1024**2)
            Path(tmp).rename(root)
    bind(pid)


def install(path, expected=None):
    pid, row = inspect_package(path)
    if expected is not None and pid!=expected:
        raise HTTPException(400,'插件与所选项目不符')
    with LOCK:
        data=states()
        if pid in data and valid(pid,data[pid]):
            raise HTTPException(409,'该插件已安装，请先卸载再更换版本')
        if pid in OFFICIAL:
            unpack(pid,path)
        elif len(data)>=40:
            raise HTTPException(409,'请先清理不再使用的插件')
        # Installation and permission grant are separate. Loading never grants access.
        if pid in data:
            revoke_links(data,pid)
        if data.get(pid,{}).get('hidden'):
            row['hidden'] = True
        data[pid] = dict(row,enabled=False,agent=False)
        save(data)
    return describe(pid,data[pid])


@router.post('/import')
def upload(file: UploadFile):
    limit=max([65536]+[item['size'] for item in CATALOG.values()])
    if not file.size or file.size>limit:
        raise HTTPException(413,'文件为空或超过当前发布包大小')
    with tempfile.TemporaryDirectory(dir=runtime_paths.ROOT_DATA_DIR) as tmp:
        path=Path(tmp)/'upload'
        with path.open('xb') as dest:
            shutil.copyfileobj(file.file,dest,1024**2)
        return install(path)


@router.post('/{pid}/install')
def download(pid: str):
    if pid not in CATALOG:
        raise HTTPException(404,'当前版本未提供该插件')
    if pid in BUILTINS:
        local = local_package(pid)
        if local:
            return install(local,pid)
    url=store_url(pid)
    if not url:
        local=local_package(pid)
        if local:
            return install(local,pid)
        raise HTTPException(409,'未配置在线插件源，请导入对应安装包')
    with tempfile.TemporaryDirectory(dir=runtime_paths.ROOT_DATA_DIR) as tmp:
        path=Path(tmp)/'download'
        try:
            with httpx.stream('GET',url,follow_redirects=False,timeout=60) as response, path.open('xb') as dest:
                response.raise_for_status()
                for chunk in response.iter_bytes(1024**2):
                    if dest.tell()+len(chunk)>CATALOG[pid]['size']:
                        raise HTTPException(400,'下载文件超出声明大小')
                    dest.write(chunk)
        except httpx.HTTPError:
            raise HTTPException(502,'插件下载失败，请检查插件源或使用本地导入') from None
        return install(path,pid)


class Access(BaseModel):
    enabled: bool
    permissions: list[str] = Field(default_factory=list)
    agent: bool = False
    share: bool = False
    sources: list[str] = Field(default_factory=list)


def shared_sources(pid, *, agent=False):
    if not enabled(pid, agent=agent):
        return set()
    return {src for src in states().get(pid, {}).get('sources', [])
            if src in SOURCES.get(pid, {}) and enabled(src, agent=agent)}


def linked(pid):
    if pid not in LINKS or not states().get(pid, {}).get('share'):
        return False
    return enabled(pid) and enabled(LINKS[pid][0])


def revoke_links(data, pid):
    for consumer in SOURCES:
        if consumer in data:
            data[consumer]['sources'] = [s for s in data[consumer].get('sources', []) if s != pid]
    for src, (target, _) in LINKS.items():
        if target == pid and src in data:
            data[src]['share'] = False
    if pid == 'inbox' and pid in data:
        data[pid].pop('rule', None)


class Visibility(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    hidden: bool


@router.put('/{pid}/sidebar')
def sidebar(pid: str, req: Visibility):
    with LOCK:
        data = states()
        row = data.get(pid)
        if not row or not row.get('enabled') or not valid(pid,row):
            raise HTTPException(409,'请先启用插件')
        row['hidden'] = req.hidden
        save(data)
        return {'hidden':req.hidden}


@router.put('/{pid}')
def change(pid: str, req: Access):
    with LOCK:
        data=states()
        if pid not in data:
            raise HTTPException(404,'插件尚未安装')
        row=data[pid]
        if req.enabled:
            if not valid(pid,row):
                raise HTTPException(409,'请先安装匹配当前版本的插件包')
            if set(req.permissions)!=set(describe(pid,row)['permissions']):
                raise HTTPException(403,'请核对并授权插件所需的权限')
            if any(src not in SOURCES.get(pid, {}) or not enabled(src) for src in req.sources):
                raise HTTPException(403,'请先启用所选数据来源')
            if pid in OFFICIAL:
                bind(pid)
        if not req.enabled:
            revoke_links(data, pid)
        row.update(sources=sorted(set(req.sources)) if req.enabled else [], enabled=req.enabled,agent=req.enabled and req.agent and pid in OFFICIAL,
                   share=req.enabled and req.share and pid in LINKS)
        save(data)
        return describe(pid,row)


@router.delete('/{pid}')
def remove(pid:str):
    with LOCK:
        data=states()
        if not data.pop(pid,None):
            raise HTTPException(404,'插件尚未安装')
        revoke_links(data, pid)
        save(data)
        # Code is immutable and shared. Only remove it after the last profile uninstalls.
        if pid in CATALOG:
            root = package_root(pid)
            for file in (runtime_paths.ROOT_DATA_DIR/'profiles').glob('*/plugins/installed.json'):
                if pid in json.loads(file.read_text('utf-8')):
                    break
            else:
                if root.is_dir() and not root.is_symlink():
                    shutil.rmtree(root, ignore_errors=True)
                READY.discard(root)
                ROUTERS.pop(pid,None)
    return {'ok':True}


def checklist(pid):
    require(pid)
    if pid in OFFICIAL:
        raise HTTPException(404,'没有清单')
    row=states()[pid]
    path=profile()/(pid+'.json')
    done=json.loads(path.read_text('utf-8')) if path.is_file() else []
    return row['items'],path,done


@router.get('/{pid}/checklist')
def get_items(pid:str):
    items,_,done=checklist(pid)
    return {'items':items,'done':[v for v in done if v in items]}


class Tick(BaseModel):
    item: str
    checked: bool


@router.put('/{pid}/checklist')
def tick(pid:str, req:Tick):
    with LOCK:
        items,path,done=checklist(pid)
        if req.item not in items:
            raise HTTPException(400,'清单项目无效')
        done=[v for v in done if v!=req.item]
        if req.checked:
            done.append(req.item)
        atomic_json(path,done)
        return {'ok':True}


@router.get('/{pid}/view')
def view(pid:str):
    if pid not in OFFICIAL:
        raise HTTPException(404,'无此插件页面')
    require(pid)
    return {'html':(package_root(pid)/'view.html').read_text('utf-8')}


def api_for(pid):
    require(pid)
    with LOCK:
        if pid not in ROUTERS:
            routes=APIRouter()
            for name in OFFICIAL[pid][3]:
                mod=importlib.import_module('backend.api.'+name.replace('-','_'))
                routes.include_router(mod.router,prefix='/api')
            ROUTERS[pid]=routes
        return ROUTERS[pid]


class PluginRoutes(BaseRoute):
    """Resolve feature routes after authentication, without modifying the live route list."""
    def matches(self,scope):
        if scope['type']=='http':
            path=scope['path']
            if path.startswith('/api/'):
                pid=PATHS.get(path[5:].split('/')[0])
                if pid:
                    return Match.FULL,{'plugin_api':pid}
            if path=='/resume' or path.startswith('/resume/'):
                return Match.FULL,{'plugin_file':'resume/'+path[8:],'spa':True}
            if path.startswith('/static/') and asset_owner(path[8:]):
                return Match.FULL,{'plugin_file':path[8:]}
        return Match.NONE,{}

    def url_path_for(self,name,**params):
        from starlette.routing import NoMatchFound
        raise NoMatchFound(name,params)

    async def handle(self,scope,receive,send):
        if 'plugin_api' in scope:
            api=await run_in_threadpool(api_for,scope['plugin_api'])
            return await api(scope,receive,send)
        request=Request(scope)
        owner=await run_in_threadpool(accounts.authenticated,request.cookies.get(accounts.COOKIE))
        if not owner:
            return await JSONResponse({'detail':'请先登录'},401)(scope,receive,send)
        rel=scope['plugin_file']
        pid=asset_owner(rel)
        with runtime_paths.account_scope(owner['id']):
            require(pid)
            root=(package_root(pid)/'frontend').resolve()
            target=(root/rel).resolve()
            if not target.is_relative_to(root):
                raise HTTPException(404,'资源不存在')
            if not target.is_file() and scope.get('spa'):
                target=root/'resume/index.html'
            if not target.is_file():
                raise HTTPException(404,'资源不存在')
            return await FileResponse(target,headers={'Cache-Control':'private, no-store','Vary':'Cookie'})(scope,receive,send)

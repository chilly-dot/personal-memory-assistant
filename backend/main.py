"""个人记忆助手 · FastAPI app 入口。

启动：
    cd personal-memory
    uvicorn backend.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.attachments import router as attachments_router
from .api.backup import router as backup_router
from .api.aihot import router as aihot_router
from .api.chat import router as chat_router
from .api.events import router as events_router
from .api.importer import router as importer_router
from .api.memory import router as memory_router
from .api.knowledge import router as knowledge_router
from .api.settings import router as settings_router
from .api.todos import router as todos_router
from .api.recycle_bin import router as recycle_bin_router
from .api.mobile import router as mobile_router
from .api.suggestions import router as suggestions_router
from .api.goals import router as goals_router
from .api.routines import router as routines_router
from .api.conversation_history import router as conversation_history_router
from .api.conversation_agent import router as conversation_agent_router
from .api.skills import router as skills_router
from .version import VERSION,BUILD
from . import server_mode
from .api.desktop import router as desktop_router


BASE_DIR = Path(__file__).parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("personal-memory")


@asynccontextmanager
async def app_lifespan(app):
    from . import runtime_paths,team_semantic_warmup
    root=runtime_paths.ROOT_DATA_DIR
    if server_mode.enabled():
        server_mode.validate_configuration()
        team_semantic_warmup.start(root)
    from . import cloud_scheduler
    scheduler=cloud_scheduler.start() if server_mode.enabled() else None
    try:yield
    finally:
        if scheduler:
            scheduler.cancel()
            try:await scheduler
            except asyncio.CancelledError:pass
        await asyncio.to_thread(team_semantic_warmup.stop,root)


app = FastAPI(
    lifespan=app_lifespan,
    title="个人记忆助手 · Personal Memory",
    version=VERSION,
    description="个人记忆系统 · DeepSeek + 本地向量检索 · FastAPI + 原生前端（含 AI 简历、学术PPT 子应用）",
)

from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler


@app.exception_handler(RequestValidationError)
async def private_validation_error(request: Request, exc: RequestValidationError):
    if request.url.path.startswith(('/api/auth/', '/api/backup/', '/api/settings', '/api/mobile/')) or server_mode.enabled():
        return JSONResponse({'detail': '提交内容格式不正确，请检查必填项和长度'}, status_code=422)
    return await request_validation_exception_handler(request, exc)


@app.middleware("http")
async def same_origin_writes(request: Request, call_next):
    """阻止其他网页向本机无鉴权服务发起写操作。"""
    if server_mode.enabled():
        if request.headers.get('host', '').lower() not in server_mode.hosts():
            return JSONResponse({'detail': '访问地址未被服务器允许'}, status_code=400)
        if request.url.scheme != 'https':
            return JSONResponse({'detail': '局域网服务必须使用 HTTPS'}, status_code=400)
        p = request.url.path
        if (p.startswith(('/api/legacy', '/api/backup/legacy', '/api/desktop', '/api/promo/')) or
                p == '/api/conversation-agent/tool-directories'):
            return JSONResponse({'detail': '局域网模式不开放本机管理操作'}, status_code=403)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        if origin:
            allowed = server_mode.origins() if server_mode.enabled() else {
                f"http://127.0.0.1:{request.url.port or 80}", f"http://localhost:{request.url.port or 80}"}
            if origin.rstrip("/") not in allowed:
                return JSONResponse({"detail": "跨站写入已阻止"}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def no_cache_static(request, call_next):
    """前端资源一律 no-cache（每次协商缓存）。

    FileResponse/StaticFiles 默认不带 Cache-Control，浏览器会启发式缓存 index.html，
    导致改版后用户刷新也看不到新样式。no-cache = 可缓存但必须回源验证（未变走 304）。
    """
    response = await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='SAMEORIGIN'
    response.headers['Referrer-Policy']='same-origin'
    response.headers['Content-Security-Policy']="frame-ancestors 'self'"
    p = request.url.path
    if p.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Vary'] = 'Cookie'
        identity = request.scope.get('pm_account_id')
        if server_mode.enabled() and identity and 200 <= response.status_code < 300:
            from . import server_sessions
            route = getattr(request.scope.get('route'), 'path', '')
            event = server_sessions.ACCOUNT_EVENTS.get((request.method, route))
            if event:
                try:
                    await asyncio.to_thread(server_sessions.record_action, identity, event, server_sessions.browser(request))
                except Exception:
                    log.error('账号操作审计写入失败，请检查存储状态')
    if p == "/" or p.startswith("/static") or p.startswith("/resume"):
        response.headers["Cache-Control"] = "no-cache"
    return response

from .api.auth import router as auth_router
from .api.teams import router as teams_router
from .api.team_reliability import router as team_reliability_router
from .team_operations import TeamOperationsMiddleware
from .api.legacy import router as legacy_router
from .accounts import AccountMiddleware
app.state.allow_legacy_test_access = False
app.add_middleware(TeamOperationsMiddleware)
app.add_middleware(AccountMiddleware, owner=app)
from .diagnostics import DiagnosticMiddleware
from .api.diagnostics import router as diagnostics_router
app.add_middleware(DiagnosticMiddleware)
app.include_router(diagnostics_router,prefix='/api')
app.include_router(auth_router, prefix="/api")
app.include_router(teams_router, prefix='/api')
app.include_router(team_reliability_router, prefix='/api')
app.include_router(desktop_router, prefix="/api")
app.include_router(legacy_router, prefix="/api")

# 路由
app.include_router(events_router, prefix="/api")
app.include_router(chat_router, prefix="/api")
app.include_router(memory_router, prefix="/api")
app.include_router(knowledge_router,prefix='/api')
app.include_router(attachments_router, prefix="/api")
from .api.file_resources import router as file_resources_router
app.include_router(file_resources_router, prefix="/api")
app.include_router(backup_router, prefix="/api")
app.include_router(aihot_router, prefix="/api")
app.include_router(importer_router, prefix="/api")
app.include_router(settings_router, prefix="/api")
app.include_router(todos_router, prefix="/api")
app.include_router(recycle_bin_router, prefix="/api")
app.include_router(mobile_router, prefix="/api")
app.include_router(suggestions_router, prefix='/api')
app.include_router(goals_router, prefix='/api')
app.include_router(routines_router, prefix='/api')
app.include_router(conversation_history_router,prefix='/api')
app.include_router(conversation_agent_router, prefix="/api")
app.include_router(skills_router, prefix="/api")


@app.get("/health")
async def health():
    return {"status": "ok", "version": app.version,"build_id":BUILD['id'],'mobile_protocol':2}


if os.environ.get("PM_ENABLE_PROMO_UPLOAD") == "1" and not server_mode.enabled():
    # 仅本地制作宣传片时启用；安装版和普通源码启动均不暴露写盘端点。
    @app.post("/api/promo/upload")
    async def promo_upload(request: Request):
        data = await request.body()
        name = request.query_params.get("name", "video-only.mp4")
        import re as _re
        if not _re.fullmatch(r"[\w.-]+", name):
            name = "video-only.mp4"
        out = FRONTEND_DIR / "promo" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        return {"written": len(data), "name": name}


@app.get("/api/system/info")
async def system_info():
    """暴露给前端的环境信息。"""
    return {
        "frontend_dir_exists": FRONTEND_DIR.exists(),
        "title": app.title,
        "version": app.version,
        "build":BUILD,
    }


from .plugins import router as plugins_router, PluginRoutes
app.include_router(plugins_router, prefix='/api')
app.router.routes.append(PluginRoutes())

# 静态前端
if FRONTEND_DIR.exists():
    @app.get("/")
    async def root():
        index = FRONTEND_DIR / "index.html"
        if index.exists():
            return FileResponse(str(index))
        return JSONResponse({"message": app.title, "hint": "frontend/index.html not found"})

    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
else:
    @app.get("/")
    async def root_fallback():
        return {"message": app.title, "docs": "/docs"}




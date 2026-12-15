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
from .api.ppt import router as ppt_router
from .api.resume import router as resume_router
from .api.settings import router as settings_router
from .api.todos import router as todos_router
from .api.recycle_bin import router as recycle_bin_router
from .api.mobile import router as mobile_router
from .api.diet import router as diet_router
from .api.suggestions import router as suggestions_router
from .api.goals import router as goals_router
from .api.routines import router as routines_router
from .api.conversation_history import router as conversation_history_router
from .api.job_agent import router as job_agent_router
from .api.interview_agent import router as interview_agent_router
from .api.conversation_agent import router as conversation_agent_router
from .api.skills import router as skills_router
from .api.career import router as career_router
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
    try:yield
    finally:await asyncio.to_thread(team_semantic_warmup.stop,root)


app = FastAPI(
    lifespan=app_lifespan,
    title="个人记忆助手 · Personal Memory",
    version=VERSION,
    description="个人记忆系统 · DeepSeek + 本地向量检索 · FastAPI + 原生前端（含 AI 简历、学术PPT 子应用）",
)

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
app.include_router(diet_router, prefix="/api")
app.include_router(suggestions_router, prefix='/api')
app.include_router(goals_router, prefix='/api')
app.include_router(routines_router, prefix='/api')
app.include_router(conversation_history_router,prefix='/api')
app.include_router(resume_router, prefix="/api")
app.include_router(ppt_router, prefix="/api")
app.include_router(job_agent_router, prefix="/api")
app.include_router(interview_agent_router, prefix="/api")
app.include_router(conversation_agent_router, prefix="/api")
app.include_router(skills_router, prefix="/api")
app.include_router(career_router, prefix="/api")


@app.get("/health")
async def health():
    return {"status": "ok", "version": app.version,"build_id":BUILD['id']}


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


# ---------------------------------------------------------------------------
# AI 简历子应用（resume-app 的 Vue 构建产物，输出到 frontend/resume/）。
# 不用 StaticFiles 挂载：/resume/aiDeep 等 SPA 路由需要回退到 index.html。
# ---------------------------------------------------------------------------
RESUME_DIST = FRONTEND_DIR / "resume"

_RESUME_NOT_BUILT = """<!doctype html><meta charset="utf-8">
<body style="font-family:sans-serif;padding:48px;text-align:center;color:#8a6d3b">
<h2>AI 简历子应用尚未构建</h2>
<p>在项目根目录执行：</p>
<pre style="display:inline-block;text-align:left;background:#FFF5DE;padding:12px 20px;border-radius:8px">cd resume-app
npm install
npm run build</pre>
<p>构建产物会输出到 frontend/resume/，然后刷新本页。</p>
</body>"""


@app.get("/resume")
@app.get("/resume/{full_path:path}")
async def resume_app(full_path: str = ""):
    if not RESUME_DIST.exists() or not (RESUME_DIST / "index.html").exists():
        from fastapi.responses import HTMLResponse
        return HTMLResponse(_RESUME_NOT_BUILT, status_code=503)
    if full_path:
        candidate = (RESUME_DIST / full_path).resolve()
        dist_root = str(RESUME_DIST.resolve()) + os.sep
        if candidate.is_file() and str(candidate).startswith(dist_root):
            return FileResponse(str(candidate))
    return FileResponse(str(RESUME_DIST / "index.html"))

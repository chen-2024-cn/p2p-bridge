"""
WebSocket 通信服务 — 主入口
负责路由注册、静态文件服务、启动/关闭
"""
import platform
import time
from pathlib import Path
from aiohttp import web

# ============================================================
# 配置 + 日志
# ============================================================
from config import (
    LOCAL_HOST, LOCAL_PORT, ACCESS_TOKEN,
    HEARTBEAT_INTERVAL, RECONNECT_DELAY, CHUNK_SIZE,
    print_config, setup_logging,
)
from ws_handler import (
    ws_handler, connected_clients, SERVICE_START_TIME,
    verify_password, create_session, validate_session, revoke_session,
)

print_config()
logger = setup_logging("server")

# ============================================================
# 静态文件目录
# ============================================================
STATIC_DIR = Path(__file__).parent / "static"

# 会话 Cookie 名称
SESSION_COOKIE = "p2p_session"

# 通用的 no-cache 响应头（确保前端始终为最新版）
NO_CACHE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}


# ============================================================
# 辅助：从请求 Cookie 中获取并校验 session
# ============================================================
def get_session(request) -> str:
    return request.cookies.get(SESSION_COOKIE, "")


def is_authenticated(request) -> bool:
    """若未启用认证则直接放行；否则校验 session cookie"""
    if not ACCESS_TOKEN:
        return True
    return validate_session(get_session(request))


# ============================================================
# 路由：健康检查  GET /health
# ============================================================
async def health_handler(request):
    uptime_seconds = int(time.time() - SERVICE_START_TIME)
    hours, remainder = divmod(uptime_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return web.json_response({
        "status": "healthy",
        "uptime": f"{hours}h {minutes}m {seconds}s",
        "uptime_seconds": uptime_seconds,
        "connections": len(connected_clients),
        "version": "3.0.0",
    })


# ============================================================
# 路由：版本信息  GET /version
# ============================================================
async def version_handler(request):
    return web.json_response({
        "name": "P2P Bridge",
        "version": "3.0.0",
        "python": platform.python_version(),
    })


# ============================================================
# 路由：主页  GET /（未登录则跳转登录页）
# ============================================================
async def index(request):
    if not is_authenticated(request):
        raise web.HTTPFound("/login")

    html_path = STATIC_DIR / "index.html"
    if not html_path.exists():
        logger.error("index.html 未找到，请检查 static/ 目录")
        return web.Response(status=500, text="index.html not found")

    template = html_path.read_text(encoding="utf-8")
    html = template.replace("{{ RECONNECT_DELAY }}", str(RECONNECT_DELAY))
    html = html.replace("{{ HEARTBEAT_INTERVAL }}", str(HEARTBEAT_INTERVAL))
    html = html.replace("{{ CHUNK_SIZE }}", str(CHUNK_SIZE))
    return web.Response(
        text=html,
        content_type="text/html",
        charset="utf-8",
        headers=NO_CACHE_HEADERS,
    )


# ============================================================
# 路由：登录页  GET /login
# ============================================================
async def login_page(request):
    # 已登录则直接进主页
    if is_authenticated(request):
        raise web.HTTPFound("/")

    html_path = STATIC_DIR / "login.html"
    if not html_path.exists():
        logger.error("login.html 未找到，请检查 static/ 目录")
        return web.Response(status=500, text="login.html not found")

    html = html_path.read_text(encoding="utf-8")
    # 登录失败时带 ?err=1，注入错误提示
    err = "1" if request.query.get("err") else ""
    html = html.replace("{{ ERROR }}", err)
    return web.Response(
        text=html,
        content_type="text/html",
        charset="utf-8",
        headers=NO_CACHE_HEADERS,
    )


# ============================================================
# 路由：提交登录  POST /login
# ============================================================
async def login_submit(request):
    if not ACCESS_TOKEN:
        # 未启用认证时直接放行
        raise web.HTTPFound("/")

    data = await request.post()
    password = str(data.get("password", "")).strip()

    if not verify_password(password):
        logger.warning(f"🚫 登录失败 | 来源: {request.remote}")
        raise web.HTTPFound("/login?err=1")

    # 校验通过：颁发 session 并写入 Cookie
    session_token = create_session()
    resp = web.HTTPFound("/")
    resp.set_cookie(
        SESSION_COOKIE, session_token,
        max_age=7 * 24 * 3600,   # 7 天
        httponly=True,           # 防 XSS 窃取
        samesite="Lax",
    )
    logger.info(f"✅ 登录成功 | 来源: {request.remote}")
    raise resp


# ============================================================
# 路由：退出登录  /logout
# ============================================================
async def logout(request):
    session_token = get_session(request)
    if session_token:
        revoke_session(session_token)
    resp = web.HTTPFound("/login")
    resp.del_cookie(SESSION_COOKIE)
    raise resp


# ============================================================
# 优雅关闭
# ============================================================
async def on_shutdown(app):
    logger.info("🛑 正在关闭服务...")
    for ws in list(connected_clients.keys()):
        if not ws.closed:
            await ws.close(code=1001, message=b"Server shutting down")
    connected_clients.clear()
    logger.info("✅ 所有连接已关闭，服务停止")


# ============================================================
# 启动
# ============================================================
app = web.Application()
app.on_shutdown.append(on_shutdown)
app.router.add_get('/', index)
app.router.add_get('/login', login_page)
app.router.add_post('/login', login_submit)
app.router.add_get('/logout', logout)
app.router.add_get('/ws', ws_handler)
app.router.add_get('/health', health_handler)
app.router.add_get('/version', version_handler)
app.router.add_static('/static/', path=str(STATIC_DIR), show_index=False)

if __name__ == '__main__':
    logger.info(f"🚀 服务启动: http://{LOCAL_HOST}:{LOCAL_PORT}")
    logger.info(f"📋 健康检查: http://{LOCAL_HOST}:{LOCAL_PORT}/health")
    web.run_app(app, host=LOCAL_HOST, port=LOCAL_PORT, handle_signals=True)
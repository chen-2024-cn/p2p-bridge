"""
WebSocket 消息处理模块
负责连接管理、认证、会话管理、消息广播、异常隔离、聊天历史持久化
"""
import json
import time
import asyncio
import os
import secrets
from pathlib import Path

from config import (
    ACCESS_TOKEN, MAX_CONNECTIONS, PING_TIMEOUT,
    HISTORY_MAX_SIZE, HISTORY_SYNC_COUNT,
    PROJECT_DIR,
    setup_logging,
)

logger = setup_logging("ws")

# 服务启动时间（供健康检查使用）
SERVICE_START_TIME = time.time()

# 存放所有活跃的 WebSocket 连接
connected_clients: dict = {}  # { ws_obj: {"ip": ..., "connected_at": ...} }

# 鉴权失败节流：同一 IP 在窗口期内只记一次 WARNING，避免日志爆炸
_auth_fail_throttle: dict = {}  # { ip: 最后警告时间戳 }
_AUTH_THROTTLE_WINDOW = 30       # 窗口秒数

# ============================================================
# Session 会话管理（登录后颁发的临时凭证，替代 URL 明文 token）
# ============================================================
SESSION_COOKIE = "p2p_session"   # Cookie 名称（python_server.py 也使用）
_sessions: dict = {}             # { session_token: {"created_at": ..., "last_used": ...} }
SESSION_TTL = 7 * 24 * 3600      # Session 有效期：7 天


def verify_password(password: str) -> bool:
    """校验登录密码"""
    return password == ACCESS_TOKEN


def create_session() -> str:
    """颁发一个新的 session token"""
    token = secrets.token_urlsafe(24)
    _sessions[token] = {
        "created_at": time.time(),
        "last_used": time.time(),
    }
    _cleanup_sessions()
    logger.info(f"🔑 已颁发新 Session | 当前活跃 Session 数: {len(_sessions)}")
    return token


def validate_session(token: str) -> bool:
    """校验 session 是否有效（未过期）"""
    if not token:
        return False
    sess = _sessions.get(token)
    if not sess:
        return False
    if time.time() - sess["created_at"] > SESSION_TTL:
        _sessions.pop(token, None)
        return False
    sess["last_used"] = time.time()
    return True


def revoke_session(token: str):
    """注销 session"""
    if _sessions.pop(token, None):
        logger.info("🔓 Session 已注销")


def _cleanup_sessions():
    """清理过期的 session"""
    now = time.time()
    expired = [t for t, s in _sessions.items() if now - s["created_at"] > SESSION_TTL]
    for t in expired:
        _sessions.pop(t, None)

# 历史文件路径
HISTORY_FILE = PROJECT_DIR / "logs" / "server_history.json"


# ============================================================
# 聊天历史管理
# ============================================================
def _load_history() -> list:
    """从磁盘加载聊天历史"""
    if not HISTORY_FILE.exists():
        return []
    try:
        text = HISTORY_FILE.read_text(encoding="utf-8")
        if not text.strip():
            return []
        return json.loads(text)
    except (json.JSONDecodeError, OSError) as e:
        logger.error(f"读取历史文件失败: {e}")
        return []


def _save_history(records: list):
    """保存聊天历史，超过大小限制自动裁剪旧记录"""
    try:
        raw = json.dumps(records, ensure_ascii=False)
        # 超过限制则从头部删除，保留最新记录
        while len(raw.encode("utf-8")) > HISTORY_MAX_SIZE and len(records) > 1:
            records.pop(0)
            raw = json.dumps(records, ensure_ascii=False)
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(raw, encoding="utf-8")
    except OSError as e:
        logger.error(f"保存历史文件失败: {e}")


def _add_history_record(msg_text: str):
    """追加一条聊天记录（非 JSON 文本消息）"""
    records = _load_history()
    records.append({
        "time": time.strftime("%H:%M:%S"),
        "text": msg_text,
    })
    _save_history(records)


# ============================================================
# 辅助函数：提取客户端信息
# ============================================================
def get_client_info(request) -> str:
    """从请求中提取 IP 和浏览器信息，用于日志追溯"""
    remote_ip = request.remote
    forwarded = request.headers.get("X-Forwarded-For", "")
    real_ip = forwarded.split(",")[0].strip() if forwarded else remote_ip
    ua = request.headers.get("User-Agent", "unknown")
    ua_short = ua[:50] + ("..." if len(ua) > 50 else "")
    return f"{real_ip} | {ua_short}"


# ============================================================
# WebSocket 连接处理入口
# ============================================================
async def ws_handler(request):
    """处理单个 WebSocket 连接的生命周期"""
    from aiohttp import web
    client_info = get_client_info(request)

    # ---- 认证校验（URL token / URL session / Cookie session 三者任一匹配即可） ----
    if ACCESS_TOKEN:
        client_token = request.query.get("token", "")
        client_session = request.query.get("session", "")
        cookie_session = request.cookies.get(SESSION_COOKIE, "")
        authorized = (
            (client_token == ACCESS_TOKEN)
            or validate_session(client_session)
            or validate_session(cookie_session)
        )
        if not authorized:
            now = time.time()
            remote_ip = request.remote
            last = _auth_fail_throttle.get(remote_ip, 0)
            if now - last > _AUTH_THROTTLE_WINDOW:
                logger.warning(f"🚫 拒绝未授权连接 | 来源: {client_info}")
                _auth_fail_throttle[remote_ip] = now
            # 建立 WS 后立即以 4001 关闭（前端识别后停止重连）
            ws = web.WebSocketResponse(heartbeat=PING_TIMEOUT)
            await ws.prepare(request)
            await ws.close(code=4001, message=b'Authentication required')
            return ws

    # ---- 连接数限制 ----
    if len(connected_clients) >= MAX_CONNECTIONS:
        logger.warning(f"🚫 连接数已满 ({MAX_CONNECTIONS}/{MAX_CONNECTIONS}) | 拒绝: {client_info}")
        return web.Response(status=503, text="Server busy, too many connections")

    ws = web.WebSocketResponse(heartbeat=PING_TIMEOUT)
    await ws.prepare(request)
    connected_clients[ws] = {
        "ip": client_info,
        "connected_at": time.strftime("%H:%M:%S"),
    }
    logger.info(f"✅ 新设备连接  | 当前 {len(connected_clients)}/{MAX_CONNECTIONS} 个连接 | 来源: {client_info}")

    # ---- 新用户推送历史记录 ----
    history = _load_history()
    if history:
        sync_records = history[-HISTORY_SYNC_COUNT:]  # 取最近 N 条
        try:
            await ws.send_str(json.dumps({
                "type": "history_sync",
                "records": sync_records,
            }, ensure_ascii=False))
            logger.info(f"📜 已推送 {len(sync_records)} 条历史记录 | 来源: {client_info}")
        except Exception as e:
            logger.error(f"推送历史失败: {e}")

    try:
        await _message_loop(ws, client_info)
    except asyncio.CancelledError:
        logger.info(f"🔌 服务关闭，主动断开 | 来源: {client_info}")
    except Exception as e:
        logger.error(f"❌ WebSocket 连接异常: {e} | 来源: {client_info}")
    finally:
        connected_clients.pop(ws, None)
        logger.info(f"🔌 连接断开  | 当前 {len(connected_clients)}/{MAX_CONNECTIONS} 个连接 | 来源: {client_info}")

    return ws


# ============================================================
# 消息循环（内部）
# ============================================================
async def _message_loop(ws, client_info: str):
    """消息接收循环，每条消息异常隔离"""
    from aiohttp import web

    async for msg in ws:
        try:
            if msg.type == web.WSMsgType.TEXT:
                try:
                    data = json.loads(msg.data)
                    if data.get('type') == 'ping':
                        continue
                    # 非控制消息 → 广播
                    await _broadcast(ws, msg.data, is_text=True)
                except json.JSONDecodeError:
                    # 普通聊天文本 → 持久化 + 广播
                    _add_history_record(msg.data)
                    await _broadcast(ws, msg.data, is_text=True)

            elif msg.type == web.WSMsgType.BINARY:
                await _broadcast(ws, msg.data, is_text=False)

            elif msg.type == web.WSMsgType.ERROR:
                exc = ws.exception()
                logger.error(f"⚠️ WebSocket 协议错误: {exc} | 来源: {client_info}")

            elif msg.type == web.WSMsgType.CLOSED:
                break

        except Exception as e:
            logger.error(f"⚠️ 消息处理异常: {e} | 来源: {client_info}")


# ============================================================
# 广播（内部）
# ============================================================
async def _broadcast(sender_ws, data, is_text: bool = True):
    """向所有其他客户端广播消息，单个客户端出错不影响其他"""
    dead_clients = []
    for client in connected_clients:
        if client is sender_ws:
            continue
        if client.closed:
            dead_clients.append(client)
            continue
        try:
            if is_text:
                await client.send_str(data)
            else:
                await client.send_bytes(data)
        except Exception as e:
            logger.error(f"⚠️ 发送消息失败（客户端可能已断开）: {e}")
            dead_clients.append(client)

    for c in dead_clients:
        connected_clients.pop(c, None)

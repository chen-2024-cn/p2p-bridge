#!/usr/bin/env python3
"""
Ngrok 内网穿透脚本（稳定性增强版）
- 自动重连（ngrok 断线后自动恢复）
- 结构化日志（控制台 + 文件）
- 优雅关闭（Ctrl+C 安全退出）
"""
import sys
import time
import signal
from pyngrok import ngrok, exception as ngrok_exc

# ============================================================
# 统一配置入口
# ============================================================
from config import (
    NGROK_AUTH_TOKEN, LOCAL_PORT,
    NGROK_RETRY_MAX, NGROK_RETRY_DELAY,
    print_config, setup_logging,
)

print_config()

# ---- 初始化日志 ----
logger = setup_logging("ngrok")

# ============================================================
# 全局状态
# ============================================================
running = True
current_tunnel = None


def shutdown(signum=None, frame=None):
    """优雅关闭"""
    global running
    running = False
    logger.info("🛑 收到退出信号，正在关闭隧道...")


# 注册信号处理
signal.signal(signal.SIGINT, shutdown)
signal.signal(signal.SIGTERM, shutdown)


# ============================================================
# 1. 认证
# ============================================================
if not NGROK_AUTH_TOKEN:
    logger.error("❌ 未设置 NGROK_AUTH_TOKEN")
    sys.exit(1)

ngrok.set_auth_token(NGROK_AUTH_TOKEN)


# ============================================================
# 2. 建立隧道（带自动重连）
# ============================================================
def connect_tunnel():
    """建立隧道，失败时重试"""
    for attempt in range(1, NGROK_RETRY_MAX + 1) if NGROK_RETRY_MAX > 0 else iter(int, 1):
        if not running:
            return None
        try:
            tunnel = ngrok.connect(str(LOCAL_PORT), "http")
            logger.info(f"✅ 隧道已建立 (第 {attempt} 次尝试)")
            logger.info(f"   公网地址: {tunnel.public_url}")
            return tunnel
        except ngrok_exc.PyngrokError as e:
            logger.warning(f"⏳ 连接失败 (第 {attempt}/{NGROK_RETRY_MAX or '∞'} 次): {e}")
            if NGROK_RETRY_MAX > 0 and attempt >= NGROK_RETRY_MAX:
                logger.error(f"❌ 已达最大重试次数 ({NGROK_RETRY_MAX})，退出")
                return None
        except Exception as e:
            logger.error(f"❌ 未知错误: {e}")
            return None

        # 等待后重试
        for _ in range(NGROK_RETRY_DELAY):
            if not running:
                return None
            time.sleep(1)

    return None


current_tunnel = connect_tunnel()
if not current_tunnel:
    logger.error("❌ 无法建立隧道，退出")
    sys.exit(1)

# ============================================================
# 3. 保活循环（断线自动重连）
# ============================================================
try:
    while running:
        time.sleep(5)  # 每 5 秒检查一次

        # 检查隧道状态
        try:
            tunnels = ngrok.get_tunnels()
            if not tunnels:
                raise ngrok_exc.PyngrokError("隧道列表为空")
        except Exception:
            logger.warning("⚠️ 隧道可能已断开，尝试重连...")

            # 清理旧隧道
            if current_tunnel:
                try:
                    ngrok.disconnect(current_tunnel.public_url)
                except Exception:
                    pass

            current_tunnel = connect_tunnel()
            if not current_tunnel:
                logger.error("❌ 重连失败，退出")
                break

except KeyboardInterrupt:
    pass  # 由 signal handler 处理
finally:
    # ---- 清理 ----
    if current_tunnel:
        try:
            ngrok.disconnect(current_tunnel.public_url)
            logger.info("🔌 隧道已断开")
        except Exception:
            pass
    ngrok.kill()
    logger.info("🛑 已退出")
"""
统一配置中心
所有模块从这里读取配置，不再各处散落 os.getenv()
"""
import os
import sys
import logging
import logging.handlers
from pathlib import Path

# 自动加载 .env 文件（如果 python-dotenv 已安装）
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # 首次运行前请执行: pip install python-dotenv
    if not os.getenv("NGROK_AUTH_TOKEN"):  # 首次运行提示
        print("💡 提示: pip install python-dotenv 可自动加载 .env 文件")

# ============================================================
# 基础配置
# ============================================================
LOCAL_HOST = os.getenv("LOCAL_HOST", "0.0.0.0")
LOCAL_PORT = int(os.getenv("LOCAL_PORT", "8080"))
PROJECT_DIR = Path(__file__).parent

# ============================================================
# Ngrok 穿透配置
# ============================================================
NGROK_AUTH_TOKEN = os.getenv("NGROK_AUTH_TOKEN", "")

# ============================================================
# 安全认证配置
# ============================================================
ACCESS_TOKEN = os.getenv("ACCESS_TOKEN", "")

# ============================================================
# WebSocket 参数配置
# ============================================================
HEARTBEAT_INTERVAL = int(os.getenv("HEARTBEAT_INTERVAL", "25000"))   # 心跳间隔 ms
RECONNECT_DELAY = int(os.getenv("RECONNECT_DELAY", "3000"))          # 重连延迟 ms
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", str(256 * 1024)))            # 文件分片大小（默认256KB）

# ============================================================
# 稳定性配置
# ============================================================
MAX_CONNECTIONS = int(os.getenv("MAX_CONNECTIONS", "10"))            # 最大并发连接数
PING_TIMEOUT = int(os.getenv("PING_TIMEOUT", "60"))                  # WebSocket 心跳超时（秒）
# Ngrok 重连参数
NGROK_RETRY_MAX = int(os.getenv("NGROK_RETRY_MAX", "5"))             # 最大重连次数（0=无限）
NGROK_RETRY_DELAY = int(os.getenv("NGROK_RETRY_DELAY", "10"))        # 重连间隔（秒）

# ============================================================
# 聊天历史配置
# ============================================================
HISTORY_MAX_SIZE = int(os.getenv("HISTORY_MAX_SIZE", str(500 * 1024)))  # 历史文件最大字节（默认500KB）
HISTORY_SYNC_COUNT = int(os.getenv("HISTORY_SYNC_COUNT", "100"))        # 新用户同步最近多少条

# ============================================================
# 日志配置
# ============================================================
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
LOG_DIR = PROJECT_DIR / "logs"
LOG_FORMAT_CONSOLE = logging.Formatter(
    fmt="%(asctime)s [%(levelname)-7s] %(message)s",
    datefmt="%H:%M:%S",
)
LOG_FORMAT_FILE = logging.Formatter(
    fmt="%(asctime)s [%(levelname)-7s] [%(name)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

# ============================================================
# Windows 安全的日志轮转 Handler
# ============================================================
class SafeRotatingFileHandler(logging.handlers.TimedRotatingFileHandler):
    """
    Windows 下多个进程可能同时打开同一日志文件，
    轮转时 os.rename 会抛 PermissionError。
    此子类捕获异常，轮转失败时继续写入原文件，不影响服务运行。
    """
    def doRollover(self):
        try:
            super().doRollover()
        except (PermissionError, OSError):
            # 轮转失败（文件被占用），继续写入当前文件
            if self.stream is None:
                self.stream = self._open()


class SafeConsoleHandler(logging.StreamHandler):
    """
    Windows 下控制台流 flush() 可能抛出 OSError: [Errno 22] Invalid argument
    （Python 3.13+/3.14 + Windows 控制台句柄异常时常见）。
    默认 logging.StreamHandler.emit 捕获异常后调用 handleError()，
    而 handleError() 会把整个堆栈打印到 stderr，导致刷屏。
    此子类覆盖 handleError()，对流写入异常静默处理，只提示一次。
    """
    _warned = False

    def handleError(self, record):
        # 对流写入失败（OSError/UnicodeEncodeError 等）静默处理
        if not SafeConsoleHandler._warned:
            SafeConsoleHandler._warned = True
            try:
                sys.stderr.write("[日志] 控制台输出异常已忽略（日志仍写入 logs/ 目录）\n")
                sys.stderr.flush()
            except Exception:
                pass
        # 不调用 super().handleError()，避免打印堆栈


# ============================================================
# 日志初始化函数
# ============================================================
def setup_logging(name: str = "server") -> logging.Logger:
    """
    初始化日志系统：
    - 控制台输出（实时查看，Windows 下控制台异常自动降级）
    - 文件轮转（保留 7 天，自动按天分割，Windows 下轮转失败自动降级）

    用法:
        logger = setup_logging(__name__)
        logger.info("服务启动")
    """
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))

    # 避免重复添加 handler（多次调用安全）
    if logger.handlers:
        return logger

    # ---- 控制台输出（安全包装，控制台异常不刷屏） ----
    console = SafeConsoleHandler(sys.stdout)
    console.setFormatter(LOG_FORMAT_CONSOLE)
    logger.addHandler(console)

    # ---- 文件输出（按天轮转，保留 7 天） ----
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    file_handler = SafeRotatingFileHandler(
        filename=LOG_DIR / f"{name}.log",
        when="midnight",
        interval=1,
        backupCount=7,
        encoding="utf-8",
    )
    file_handler.suffix = "%Y-%m-%d"
    file_handler.setFormatter(LOG_FORMAT_FILE)
    logger.addHandler(file_handler)

    return logger


# ============================================================
# 打印当前配置（启动时显示，方便排查）
# ============================================================
def print_config():
    print("=" * 50)
    print("📋 当前配置:")
    print(f"   LOCAL_HOST         = {LOCAL_HOST}")
    print(f"   LOCAL_PORT         = {LOCAL_PORT}")
    print(f"   LOG_LEVEL          = {LOG_LEVEL}")
    print(f"   NGROK_AUTH_TOKEN   = {'✅ 已设置' if NGROK_AUTH_TOKEN else '❌ 未设置'}")
    print(f"   ACCESS_TOKEN       = {'🔒 ' + ACCESS_TOKEN[:4] + '****' if ACCESS_TOKEN else '⚠️  未设置（无认证）'}")
    print(f"   HEARTBEAT_INTERVAL = {HEARTBEAT_INTERVAL}ms")
    print(f"   RECONNECT_DELAY    = {RECONNECT_DELAY}ms")
    print(f"   CHUNK_SIZE         = {CHUNK_SIZE} bytes ({CHUNK_SIZE // 1024}KB)")
    print(f"   MAX_CONNECTIONS    = {MAX_CONNECTIONS}")
    print(f"   PING_TIMEOUT       = {PING_TIMEOUT}s")
    print(f"   NGROK_RETRY_MAX    = {NGROK_RETRY_MAX} (0=无限)")
    print(f"   NGROK_RETRY_DELAY  = {NGROK_RETRY_DELAY}s")
    print(f"   HISTORY_MAX_SIZE   = {HISTORY_MAX_SIZE // 1024}KB")
    print(f"   HISTORY_SYNC_COUNT = {HISTORY_SYNC_COUNT} 条")
    print("=" * 50)

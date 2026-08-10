# P2P Bridge — 点对点实时通信服务

> 当前版本 v3.0.0 · 基于 WebSocket + ngrok 隧道
>
> 仓库地址：https://github.com/chen-2024-cn/p2p-bridge

基于 **aiohttp + ngrok** 的 WebSocket 实时通信系统，支持跨 NAT/防火墙的点对点消息互通与大文件传输。无需公网 IP、无需服务器部署，双击即可建立加密通信隧道。

---

##  快速开始

### 环境要求

- Python 3.9+
- ngrok 免费账号（[ngrok.com](https://ngrok.com) 注册获取 Token）

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置

```bash
# 复制配置模板
copy .env.example .env

# 编辑 .env，填入你的真实值
#   NGROK_AUTH_TOKEN=你的ngrok_token     ← 必填
#   ACCESS_TOKEN=你的通信密码             ← 强烈建议设置
```

### 3. 启动

```bash
# Windows 一键启动（推荐）
双击 start.bat

# 或手动启动
python python_server.py       # 终端 1：启动 WebSocket 服务
python net_penetration.py     # 终端 2：启动 ngrok 内网穿透
```

### 4. 使用

将启动日志中显示的公网地址发给对方：

```
https://xxxx.ngrok-free.app/?token=你的通信密码
```

双方打开同一地址即可开始实时聊天和文件互传。

---

##  系统架构

```
┌──────────────┐         WebSocket          ┌──────────────┐
│   电脑 A     │ ◄═══════════════════════►  │   电脑 B     │
│  (浏览器)    │           ↑                │  (浏览器)    │
└──────┬───────┘           │                └──────┬───────┘
       │                   │                       │
       │  localhost:8080   │   ngrok 公网隧道       │  localhost:8080
       ▼                   │                       ▼
┌──────────────┐    ┌──────┴──────┐    ┌──────────────┐
│python_server │◄───│net_penetrat │◄───│  ngrok Cloud │
│  (aiohttp)   │    │  (pyngrok)  │    │  (反向代理)   │
└──────────────┘    └─────────────┘    └──────────────┘
       │
       ▼
┌──────────────┐
│logs/         │
│ ├─ server.log│  ← 结构化日志（按天轮转，保留 7 天）
│ ├─ ngrok.log │  ← 穿透连接日志
│ └─ history   │  ← 聊天历史持久化（JSON）
└──────────────┘
```

---

##  项目结构

```
├── .env                    # 配置文件（gitignore，不提交）
├── .env.example            # 配置模板（可提交）
├── .gitignore
├── README.md               # 项目说明
├── requirements.txt        # Python 依赖清单
├── start.bat               # Windows 一键启动脚本
│
├── config.py               # 统一配置中心（环境变量 → 全局配置）
├── python_server.py        # 服务主入口（路由注册 / 静态文件 / 优雅关闭）
├── ws_handler.py           # WebSocket 核心（认证 / 广播 / 历史 / 异常隔离）
├── net_penetration.py      # Ngrok 穿透客户端（自动重连 / 保活）
│
├── static/
│   └── index.html          # 前端 SPA（Glassmorphism 深色科技风 UI）
│
├── logs/                   # 运行时日志（自动生成，保留 7 天）
│   ├── server.log
│   ├── ngrok.log
│   └── server_history.json
│
└── docs/
    └── technical-overview.md  # 技术方案文档（可用于简历）
```

---

##  配置参数全表

### 基础

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `LOCAL_HOST` | `0.0.0.0` | HTTP 监听地址 |
| `LOCAL_PORT` | `8080` | HTTP 监听端口 |
| `LOG_LEVEL` | `INFO` | 日志级别：`DEBUG` / `INFO` / `WARNING` / `ERROR` |

### 安全

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `NGROK_AUTH_TOKEN` | — | Ngrok 认证令牌（必填） |
| `ACCESS_TOKEN` | — | WebSocket 通信密钥（不设置则无认证） |

### WebSocket

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `HEARTBEAT_INTERVAL` | `25000` | 客户端心跳间隔（毫秒） |
| `RECONNECT_DELAY` | `3000` | 客户端断线重连延迟（毫秒） |
| `CHUNK_SIZE` | `262144` | 文件传输分片大小（256KB） |
| `PING_TIMEOUT` | `60` | WebSocket 心跳超时（秒） |
| `MAX_CONNECTIONS` | `10` | 最大并发 WebSocket 连接数 |

### Ngrok

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `NGROK_RETRY_MAX` | `5` | 隧道重连最大次数（`0` = 无限） |
| `NGROK_RETRY_DELAY` | `10` | 隧道重连间隔（秒） |

### 聊天历史

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `HISTORY_MAX_SIZE` | `512000` | 历史文件最大体积（500KB），超出自动删除旧记录 |
| `HISTORY_SYNC_COUNT` | `100` | 新用户连接时同步最近多少条 |

---

##  健康检查

```bash
curl http://localhost:8080/health
```

```json
{
  "status": "healthy",
  "uptime": "2h 35m 12s",
  "uptime_seconds": 9312,
  "connections": 2,
  "version": "3.0.0"
}
```

可用于监控系统（Prometheus / UptimeRobot / 自定义脚本）定期探测。

---

##  安全特性

| 层次 | 措施 |
|------|------|
| 传输层 | TLS 加密（ngrok 免费隧道自带 HTTPS） |
| 应用层 | 预共享密钥认证（`ACCESS_TOKEN`），错误返回 403 |
| 连接层 | IP + User-Agent 日志追溯，异常连接标记 WARNING |
| 资源层 | 最大连接数限制（防 DoS）、心跳超时自动断开僵死连接 |
| 配置层 | `.env` 排除 Git 提交，Token 不入源码 |

---

##  技术栈

| 层级 | 技术 | 用途 |
|------|------|------|
| 后端框架 | **aiohttp** (Python) | 异步 HTTP + WebSocket 服务 |
| 内网穿透 | **pyngrok** + ngrok Cloud | NAT 穿透，公网可达 |
| 前端 | 原生 HTML5/CSS3/JavaScript | 零框架 SPA，Glassmorphism UI |
| 文件传输 | **WebSocket Binary Frame** | ArrayBuffer 直传，零编码开销 |
| 日志 | `logging.handlers.TimedRotatingFileHandler` | 按天轮转，保留 7 天 |
| 配置 | `python-dotenv` | 12-Factor App 风格环境变量管理 |
| 协议 | **WebSocket (RFC 6455)** | 全双工实时通信 |

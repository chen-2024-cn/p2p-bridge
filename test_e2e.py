"""端到端自动化测试：验证服务、消息、文件传输、认证"""
import asyncio
import json
import os
import sys

import aiohttp

sys.path.insert(0, os.path.dirname(__file__))
from config import ACCESS_TOKEN, LOCAL_PORT

BASE = f"http://127.0.0.1:{LOCAL_PORT}"
WS = f"ws://127.0.0.1:{LOCAL_PORT}/ws"

results = []

def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"{'✅' if ok else '❌'} {name} {detail}")


async def main():
    # ---- 1. 健康检查 ----
    async with aiohttp.ClientSession() as s:
        async with s.get(BASE + "/health") as r:
            data = await r.json()
            check("健康检查 /health", r.status == 200 and data["status"] == "healthy", str(data))

    # ---- 2. 主页访问控制（未登录应跳转登录页） ----
    async with aiohttp.ClientSession() as s:
        async with s.get(BASE + "/", allow_redirects=False) as r:
            check("未登录访问 / 跳转登录页",
                  r.status == 302 and r.headers.get("Location") == "/login",
                  f"状态={r.status}, Location={r.headers.get('Location')}")

    # ---- 2b. 登录后主页渲染（无模板残留） ----
    jar = aiohttp.CookieJar(unsafe=True)
    async with aiohttp.ClientSession(cookie_jar=jar) as s:
        await s.post(BASE + "/login", data={"password": ACCESS_TOKEN})
        async with s.get(BASE + "/") as r:
            html = await r.text()
            check("登录后主页渲染", r.status == 200 and "{{" not in html and "P2P Bridge" in html,
                  f"状态={r.status}, 模板残留={'有' if '{{' in html else '无'}")

    # ---- 3. 认证测试：错误 token 应被 4001 关闭 ----
    async with aiohttp.ClientSession() as s:
        try:
            async with s.ws_connect(WS + "?token=wrong_token") as ws:
                msg = await ws.receive(timeout=5)
                closed = (msg.type == aiohttp.WSMsgType.CLOSE or msg.type == aiohttp.WSMsgType.CLOSED)
                check("认证拒绝(错误token)", closed and ws.close_code == 4001,
                      f"close_code={ws.close_code}")
        except Exception as e:
            check("认证拒绝(错误token)", False, f"异常: {e}")

    # ---- 4. 消息互通测试 ----
    async with aiohttp.ClientSession() as s:
        tok = f"?token={ACCESS_TOKEN}"
        async with s.ws_connect(WS + tok) as a, s.ws_connect(WS + tok) as b:
            # b 可能收到 history_sync，先消耗掉
            async def drain_history(ws):
                while True:
                    try:
                        m = await asyncio.wait_for(ws.receive(), timeout=1.5)
                        if m.type == aiohttp.WSMsgType.TEXT:
                            d = json.loads(m.data)
                            if d.get("type") == "history_sync":
                                continue
                        break
                    except asyncio.TimeoutError:
                        break
            await drain_history(b)

            # a 发消息 → b 应收到
            await a.send_str("测试消息-端到端")
            msg = await asyncio.wait_for(b.receive(), timeout=5)
            check("文本消息互通", msg.type == aiohttp.WSMsgType.TEXT and msg.data == "测试消息-端到端",
                  f"收到: {msg.data if msg.type == aiohttp.WSMsgType.TEXT else msg.type}")

            # ---- 5. 文件传输测试（二进制协议 v2：分片携带 16 字节文件 ID 前缀） ----
            file_payload = os.urandom(700 * 1024)  # 700KB 测试数据（跨多个分片）
            file_id = "A" * 16
            await a.send_str(json.dumps({
                "type": "file_start", "id": file_id,
                "name": "test.bin", "size": len(file_payload)
            }))
            # b 先收到 file_start 文本帧
            m1 = await asyncio.wait_for(b.receive(), timeout=5)
            ok_start = m1.type == aiohttp.WSMsgType.TEXT and "file_start" in m1.data
            # 发送带 ID 前缀的二进制分片
            chunk = 256 * 1024
            for i in range(0, len(file_payload), chunk):
                await a.send_bytes(file_id.encode("ascii") + file_payload[i:i+chunk])
            await a.send_str(json.dumps({"type": "file_end", "id": file_id}))
            # b 接收二进制分片并校验完整性
            received = b""
            got_end = False
            while not got_end:
                m = await asyncio.wait_for(b.receive(), timeout=5)
                if m.type == aiohttp.WSMsgType.BINARY:
                    assert m.data[:16] == file_id.encode("ascii"), "分片缺失文件 ID 前缀"
                    received += m.data[16:]
                elif m.type == aiohttp.WSMsgType.TEXT and "file_end" in m.data:
                    got_end = True
            check("文件传输(二进制分片)", ok_start and received == file_payload,
                  f"发送 {len(file_payload)} 字节, 接收 {len(received)} 字节, 一致性={'一致' if received == file_payload else '不一致'}")

    # ---- 汇总 ----
    failed = [r for r in results if not r[1]]
    print("\n" + "=" * 50)
    print(f"测试完成: {len(results) - len(failed)}/{len(results)} 通过")
    if failed:
        print("失败项:")
        for name, _, detail in failed:
            print(f"  ❌ {name}: {detail}")
        sys.exit(1)
    else:
        print("🎉 全部测试通过！")


asyncio.run(main())

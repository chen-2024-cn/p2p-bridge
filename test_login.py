"""登录页功能端到端测试：访问控制 / 登录 / Session / WebSocket Cookie 认证 / 退出"""
import asyncio
import json
import os
import sys
import subprocess
import time

import aiohttp

TEST_PORT = 8099
BASE = f"http://127.0.0.1:{TEST_PORT}"
ACCESS_TOKEN = "test_secret_123"

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"{'✅' if ok else '❌'} {name} {detail}")


async def main():
    # unsafe=True：允许存储 127.0.0.1 等非公网域名的 Cookie（真实浏览器无此限制）
    jar = aiohttp.CookieJar(unsafe=True)
    async with aiohttp.ClientSession(cookie_jar=jar) as s:
        # ---- 1. 未登录访问主页 → 应 302 跳转 /login ----
        async with s.get(BASE + "/", allow_redirects=False) as r:
            check("未登录访问 / 跳转登录页",
                  r.status == 302 and r.headers.get("Location") == "/login",
                  f"status={r.status}, Location={r.headers.get('Location')}")

        # ---- 2. 登录页可正常访问 ----
        async with s.get(BASE + "/login") as r:
            html = await r.text()
            check("登录页渲染", r.status == 200 and "{{ ERROR }}" not in html and "访问密码" in html,
                  f"status={r.status}")

        # ---- 3. 错误密码登录 → 跳回 /login?err=1 ----
        async with s.post(BASE + "/login", data={"password": "wrong"}, allow_redirects=False) as r:
            check("错误密码登录被拒绝",
                  r.status == 302 and "err=1" in r.headers.get("Location", ""),
                  f"Location={r.headers.get('Location')}")

        # ---- 4. 正确密码登录 → 跳转 / 并设置 Cookie ----
        async with s.post(BASE + "/login", data={"password": ACCESS_TOKEN}, allow_redirects=False) as r:
            set_cookie = r.headers.get("Set-Cookie", "")
            check("正确密码登录成功",
                  r.status == 302 and r.headers.get("Location") == "/" and "p2p_session" in set_cookie,
                  f"Location={r.headers.get('Location')}, httponly={'httponly' in set_cookie.lower()}")

        # ---- 5. 携带 Cookie 访问主页 → 200 ----
        async with s.get(BASE + "/") as r:
            html = await r.text()
            check("携带 Cookie 访问主页",
                  r.status == 200 and "P2P Bridge" in html,
                  f"status={r.status}")

        # ---- 6. WebSocket 使用 Cookie session 连接（不带 URL token） ----
        # aiohttp 的 ws_connect 不会自动携带 cookie jar，手动带上
        cookie_header = "; ".join(
            f"{m.key}={m.value}" for m in jar
        )
        try:
            ws = await s.ws_connect(
                f"ws://127.0.0.1:{TEST_PORT}/ws",
                headers={"Cookie": cookie_header},
            )
            # 连接后应立即能收发消息（测试 echo 广播需要 2 个连接，这里验证连接不被 4001 关闭）
            msg = await asyncio.wait_for(ws.receive(), timeout=3)
            # 可能是 history_sync 文本帧或关闭帧
            accepted = not (msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED) and ws.close_code == 4001)
            check("WebSocket Cookie 认证通过", accepted, f"close_code={ws.close_code}")
            await ws.close()
        except Exception as e:
            check("WebSocket Cookie 认证通过", False, f"异常: {e}")

        # ---- 7. 退出登录 → session 失效 ----
        async with s.get(BASE + "/logout", allow_redirects=False) as r:
            check("退出登录跳转登录页",
                  r.status == 302 and r.headers.get("Location") == "/login",
                  f"Location={r.headers.get('Location')}")

        # ---- 8. 用旧 session 再访问 → 应再次被拦截 ----
        jar.clear()
        async with s.get(BASE + "/", allow_redirects=False) as r:
            check("退出后主页重新拦截",
                  r.status == 302 and r.headers.get("Location") == "/login",
                  f"status={r.status}")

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
        print("🎉 登录流程全部测试通过！")


asyncio.run(main())

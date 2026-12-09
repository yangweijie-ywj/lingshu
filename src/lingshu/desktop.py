"""Windows 电脑端桌面 App：启动同伴服务并打开图形界面。"""

from __future__ import annotations

import threading
import time
import webbrowser
from typing import TYPE_CHECKING

from lingshu.hub import local_ipv4

if TYPE_CHECKING:
    from lingshu.hub import LingshuHub


def open_desktop_window(url: str) -> str:
    """尽量用原生窗口打开桌面 UI；失败则回退系统浏览器。

    返回实际使用的后端名称：webview / browser。
    """
    try:
        import webview  # type: ignore

        def _run() -> None:
            webview.create_window("灵枢", url, width=1280, height=800)
            webview.start()

        thread = threading.Thread(target=_run, daemon=True)
        thread.start()
        return "webview"
    except Exception:
        webbrowser.open(url)
        return "browser"


def run_desktop(
    hub: "LingshuHub",
    *,
    host: str = "0.0.0.0",
    port: int = 17820,
    open_ui: bool = True,
) -> None:
    """启动同伴 HTTP + 桌面 Web UI（阻塞直到 Ctrl+C）。"""
    from lingshu.serve import create_server

    httpd = create_server(hub, host=host, port=port)
    actual_port = httpd.server_address[1]
    httpd.listen_port = actual_port
    display = local_ipv4() if host in {"0.0.0.0", "::"} else host
    ui_url = f"http://127.0.0.1:{actual_port}/app/"
    model_label = hub.settings.model
    if hub.mock:
        model_label = f"{model_label}（mock）"

    print("灵枢电脑端已启动（Windows 桌面 App 第一版）")
    print(f"  界面地址    {ui_url}")
    print(f"  局域网地址  {display}:{actual_port}")
    print(f"  邀请码      {hub.invite}")
    print(f"  工作目录    {hub.settings.workdir}")
    print(f"  模型        {model_label}")
    print("手机可扫界面「手机遥控」中的二维码配对；USB 时另开窗口运行 lingshu phone-link。")
    print("按 Ctrl+C 停止。")

    server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    server_thread.start()

    # 等端口就绪再开窗口，避免首屏空白
    time.sleep(0.35)
    backend = "none"
    if open_ui:
        backend = open_desktop_window(ui_url)
        print(f"  窗口后端    {backend}")

    try:
        while server_thread.is_alive():
            server_thread.join(timeout=0.5)
    except KeyboardInterrupt:
        print("\n已停止电脑端。")
    finally:
        httpd.shutdown()
        httpd.server_close()

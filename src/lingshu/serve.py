"""局域网网关：安卓 App 配对电脑上的灵枢 Agent。"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from lingshu.hub import LingshuHub, PairLockedError, local_ipv4

_MAX_BODY = 1_000_000


class BodyTooLarge(Exception):
    pass


class LingshuHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr: tuple[str, int], hub: LingshuHub) -> None:
        super().__init__(addr, Handler)
        self.hub = hub


class Handler(BaseHTTPRequestHandler):
    server: LingshuHTTPServer

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def do_OPTIONS(self) -> None:
        self._send(204, b"", extra={"Access-Control-Allow-Methods": "GET, POST, PATCH, OPTIONS"})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)
        hub = self.server.hub

        if path in {"/", "/v1/hello"}:
            self._json(
                200,
                {
                    "brand": "灵枢",
                    "product": "lingshu",
                    "mode": "companion",
                    "pair": "/v1/pair",
                    "hint": "用电脑上打印的 6 位邀请码配对；每台手机会拿到独立口令",
                },
                auth=False,
            )
            return
        if path == "/v1/pair":
            self._json(405, {"error": "请用 POST"}, auth=False)
            return

        if not self._authorized():
            return

        if path == "/v1/status":
            self._json(200, hub.status())
            return
        if path == "/v1/threads":
            self._json(200, {"threads": hub.list_threads()})
            return
        if path.startswith("/v1/threads/") and path.endswith("/events"):
            tid = path.split("/")[3]
            after = int((qs.get("after") or ["0"])[0] or 0)
            events = hub.wait_events(tid, after)
            if events is None:
                self._json(404, {"error": "会话不存在"})
                return
            self._json(200, {"events": events})
            return
        if path.startswith("/v1/threads/"):
            tid = path.split("/")[3]
            data = hub.get_thread(tid)
            if data is None:
                self._json(404, {"error": "会话不存在"})
                return
            self._json(200, data)
            return
        self._json(404, {"error": "未知接口"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            body = self._read_json()
        except BodyTooLarge:
            self._json(413, {"error": "请求体过大"}, auth=False)
            return
        hub = self.server.hub
        if path == "/v1/pair":
            try:
                invite = str(body.get("invite") or body.get("code") or "")
                name = str(body.get("name") or "")
                self._json(201, hub.pair_device(invite, name), auth=False)
            except PairLockedError as exc:
                self._json(429, {"error": str(exc)}, auth=False)
            except ValueError as exc:
                self._json(401, {"error": str(exc)}, auth=False)
            return
        if not self._authorized():
            return
        try:
            if path == "/v1/threads":
                title = str(body.get("title") or "")
                self._json(201, hub.create_thread(title))
                return
            if path.startswith("/v1/threads/") and path.endswith("/messages"):
                tid = path.split("/")[3]
                text = str(body.get("text") or body.get("content") or "")
                self._json(202, hub.post_message(tid, text))
                return
            if path.startswith("/v1/approvals/"):
                aid = path.split("/")[3]
                allow = bool(body.get("allow", True))
                self._json(200, hub.resolve_approval(aid, allow))
                return
        except KeyError:
            self._json(404, {"error": "对象不存在"})
            return
        except (ValueError, RuntimeError) as exc:
            self._json(400, {"error": str(exc)})
            return
        self._json(404, {"error": "未知接口"})

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if not self._authorized():
            return
        try:
            body = self._read_json()
        except BodyTooLarge:
            self._json(413, {"error": "请求体过大"})
            return
        if path == "/v1/settings":
            model = str(body.get("model") or "")
            try:
                self._json(200, self.server.hub.set_model(model))
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            return
        self._json(404, {"error": "未知接口"})

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization") or ""
        token = ""
        if header.lower().startswith("bearer "):
            token = header[7:].strip()
        if not token:
            token = self.headers.get("X-Lingshu-Token") or ""
        if self.server.hub.check_token(token):
            return True
        self._json(401, {"error": "配对口令无效"}, auth=False)
        return False

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if length <= 0:
            return {}
        if length > _MAX_BODY:
            raise BodyTooLarge
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def _json(self, code: int, payload: dict[str, Any], *, auth: bool = True) -> None:
        blob = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        extra = {"Content-Type": "application/json; charset=utf-8"}
        if not auth:
            extra["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-Lingshu-Token"
        self._send(code, blob, extra=extra)

    def _send(self, code: int, body: bytes, extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", "*")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)


def serve_forever(hub: LingshuHub, *, host: str = "0.0.0.0", port: int = 17820) -> None:
    httpd = LingshuHTTPServer((host, port), hub)
    display = local_ipv4() if host in {"0.0.0.0", "::"} else host
    print("灵枢同伴服务已启动（免注册：邀请码配对，每台手机独立口令）")
    print(f"  电脑地址    {display}:{port}")
    print(f"  邀请码      {hub.invite}")
    print(f"  已配对手机  {len(hub.pairing.devices)} 台")
    print(f"  工作目录    {hub.settings.workdir}")
    print(f"  模型        {'mock' if hub.mock else hub.settings.model}")
    print("办公室网往往隔离设备。插着 USB 时另开一个窗口运行：  lingshu phone-link")
    print("App 里填 127.0.0.1 / 17820 / 邀请码。多人使用：把邀请码给对方，各自配对即可。")
    print("按 Ctrl+C 停止。")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止同伴服务。")
    finally:
        httpd.server_close()

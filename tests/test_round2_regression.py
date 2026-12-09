"""第二轮回归：BUG-03/17/18/21/22/23/26/27/31/34/37 等。"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from lingshu.accounts import (
    AccountStore,
    LOGIN_EMAIL_FREE_ATTEMPTS,
    LOGIN_FREE_ATTEMPTS,
    LoginLockedError,
)
from lingshu.cloud import TaskRunner, create_app
from lingshu.config import Settings
from lingshu.connection import parse_pair_uri
from lingshu.hub import LingshuHub, display_host_for_bind
from lingshu.pairing import PairingStore
from lingshu.redact import redact_text, redact_tool_output
from lingshu.safety import inspect_shell
from lingshu.serve import create_server


@pytest.fixture()
def hub_server(tmp_path: Path):
    settings = Settings(workdir=tmp_path, model="gpt-test", api_key="")
    pairing = PairingStore(path=tmp_path / "companion.json")
    hub = LingshuHub(settings, mock=True, pairing=pairing, threads_path=tmp_path / "threads.json")
    httpd = create_server(hub, host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    httpd.listen_port = port
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        yield hub, base, port, httpd
    finally:
        httpd.shutdown()
        httpd.server_close()


def _desktop_session(client: httpx.Client, base: str, httpd) -> str:
    """先打开 /app/ 拿 cookie，再 bootstrap 取 token。"""
    page = client.get(f"{base}/app/")
    assert page.status_code == 200
    assert "lingshu_ui" in page.headers.get("set-cookie", "")
    boot = client.get(f"{base}/v1/desktop/bootstrap")
    assert boot.status_code == 200, boot.text
    return boot.json()["token"]


# --- BUG-26 ---


def test_desktop_bootstrap_requires_ui_cookie(hub_server) -> None:
    hub, base, _port, httpd = hub_server
    with httpx.Client(timeout=5.0) as client:
        # 无 cookie → 403
        bare = client.get(f"{base}/v1/desktop/bootstrap")
        assert bare.status_code == 403
        assert "凭证" in bare.json()["error"]
        assert "access-control-allow-origin" not in {k.lower() for k in bare.headers.keys()}

        # 伪造 Host → 403（即使有 cookie）
        page = client.get(f"{base}/app/")
        assert page.status_code == 200
        bad_host = client.get(
            f"{base}/v1/desktop/bootstrap",
            headers={"Host": "evil.example"},
        )
        assert bad_host.status_code == 403

        # 跨源 Origin（不同端口）→ 403
        cross = client.get(
            f"{base}/v1/desktop/bootstrap",
            headers={"Origin": "http://127.0.0.1:18999"},
        )
        assert cross.status_code == 403

        # 正常同机 /app/ 会话 → 200
        token = _desktop_session(client, base, httpd)
        assert token == hub.pairing.desktop_token


def test_favicon_no_auth(hub_server) -> None:
    _hub, base, _port, _httpd = hub_server
    with httpx.Client(timeout=5.0) as client:
        res = client.get(f"{base}/favicon.ico")
        assert res.status_code == 204


# --- BUG-03 ---


def test_deny_quoted_root_rm() -> None:
    for cmd in [
        "rm -r -f '/'",
        'rm -r -f "/"',
        "rm -rf ~",
        "rm --recursive --force $HOME",
    ]:
        result = inspect_shell(cmd)
        assert not result.allowed, cmd
        assert "拒绝" in result.reason


def test_confirm_overwrite_and_script_delete() -> None:
    cases = [
        "dd if=/dev/zero of=file",
        "cp /dev/null file",
        "echo a | tee f",
        'node -e "fs.rmSync(\'x\')"',
        "mv file /tmp/",
    ]
    for cmd in cases:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert result.needs_confirm, cmd


def test_safe_commands_still_allowed() -> None:
    for cmd in ["ls -la", "git status", "echo hello", "cat README.md"]:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert not result.needs_confirm, cmd


# --- BUG-18 ---


def test_redact_aws_github_pat_redis() -> None:
    text = (
        "AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY\n"
        "token=github_pat_11AAAAAAA_abcdefghijklmnopqrstuvwxyz0123456789ABCDEF\n"
        "redis://:passw0rd@127.0.0.1:6379/0\n"
    )
    redacted = redact_text(text)
    assert "wJalrXUtnFEMI" not in redacted
    assert "github_pat_" not in redacted
    assert "passw0rd" not in redacted
    assert "redis://:***@" in redacted


def test_env_example_not_blanket_redacted() -> None:
    output = '{"ok": true, "content": "FOO=bar\\nAPI_KEY=sk-abcdefghijklmnopqrstuvwxyz0123"}'
    redacted = redact_tool_output(".env.example", output)
    assert "已脱敏" not in redacted
    assert "FOO=bar" in redacted
    assert "sk-abcdefghijklmnopqrstuvwxyz0123" not in redacted


# --- BUG-21 ---


def test_model_empty_and_too_long_rejected(hub_server) -> None:
    hub, base, _port, httpd = hub_server
    with httpx.Client(timeout=5.0) as client:
        token = _desktop_session(client, base, httpd)
        empty = client.patch(
            f"{base}/v1/settings",
            headers={"X-Lingshu-Token": token},
            content=json.dumps({"model": ""}),
        )
        assert empty.status_code == 400
        assert "空" in empty.json()["error"]

        long = client.patch(
            f"{base}/v1/settings",
            headers={"X-Lingshu-Token": token},
            content=json.dumps({"model": "m" * 5000}),
        )
        assert long.status_code == 400
        assert "过长" in long.json()["error"]
        assert hub.settings.model == "gpt-test"


# --- BUG-17 ---


def test_thread_detail_includes_truncated(hub_server) -> None:
    hub, base, _port, httpd = hub_server
    tid = hub.create_thread("big")["id"]
    state = hub._get(tid)
    assert state is not None
    for i in range(501):
        hub._push(state, "delta", {"text": str(i)})
    with httpx.Client(timeout=5.0) as client:
        token = _desktop_session(client, base, httpd)
        detail = client.get(f"{base}/v1/threads/{tid}", headers={"X-Lingshu-Token": token})
        assert detail.status_code == 200
        body = detail.json()
        assert body.get("truncated") is True
        assert body["truncated_before_id"] > 0


# --- BUG-22 / 23 ---


def test_threads_persist_across_hub_restart(tmp_path: Path) -> None:
    settings = Settings(workdir=tmp_path, model="m", api_key="")
    pairing = PairingStore(path=tmp_path / "companion.json")
    threads_path = tmp_path / "threads.json"
    hub1 = LingshuHub(settings, mock=True, pairing=pairing, threads_path=threads_path)
    tid = hub1.create_thread("keep-me")["id"]
    state = hub1._get(tid)
    assert state is not None
    hub1._push(state, "user", {"text": "你好"})
    assert threads_path.is_file()
    assert (threads_path.stat().st_mode & 0o777) == 0o600

    hub2 = LingshuHub(settings, mock=True, pairing=pairing, threads_path=threads_path)
    got = hub2.get_thread(tid)
    assert got is not None
    assert got["title"] == "keep-me"
    assert any(e["kind"] == "user" for e in got["events"])


def test_cloud_tasks_persist(tmp_path: Path) -> None:
    secret = b"x" * 32
    accounts = AccountStore(tmp_path / "accounts.db", secret)
    user = accounts.register("t@example.com", "password123")
    persist = tmp_path / "tasks.json"
    runner = TaskRunner(accounts, root=tmp_path / "work", mock=True, sandbox=False, persist_path=persist)
    task = runner.create(user.id, "写一个 hello")
    for _ in range(100):
        t = runner.get(user.id, task.id)
        assert t is not None
        if t.status in {"done", "error"}:
            break
        import time

        time.sleep(0.05)
    assert persist.is_file()
    assert (persist.stat().st_mode & 0o777) == 0o600

    runner2 = TaskRunner(accounts, root=tmp_path / "work", mock=True, sandbox=False, persist_path=persist)
    listed = runner2.list_for(user.id)
    assert any(t["id"] == task.id for t in listed)
    accounts.close()


# --- BUG-27 ---


def test_display_host_respects_bind() -> None:
    assert display_host_for_bind("127.0.0.1") == "127.0.0.1"
    assert display_host_for_bind("localhost") == "127.0.0.1"


def test_connection_info_loopback_bind(hub_server) -> None:
    hub, base, port, httpd = hub_server
    assert httpd.listen_host == "127.0.0.1"
    with httpx.Client(timeout=5.0) as client:
        token = _desktop_session(client, base, httpd)
        conn = client.get(f"{base}/v1/connection", headers={"X-Lingshu-Token": token})
        assert conn.status_code == 200
        body = conn.json()
        assert body["host"] == "127.0.0.1"
        assert "127.0.0.1" in body["pair_uri"]
        assert body.get("loopback_only") is True


# --- BUG-31 ---


def test_phone_cannot_escape_workdir_root(hub_server, tmp_path: Path) -> None:
    hub, base, _port, httpd = hub_server
    phone = hub.pair_device(hub.invite, "phone")
    with httpx.Client(timeout=5.0) as client:
        bad = client.patch(
            f"{base}/v1/settings",
            headers={"X-Lingshu-Token": phone["token"]},
            content=json.dumps({"workdir": "/"}),
        )
        assert bad.status_code == 400
        assert "启动工作目录" in bad.json()["error"]

        child = tmp_path / "sub"
        child.mkdir()
        ok = client.patch(
            f"{base}/v1/settings",
            headers={"X-Lingshu-Token": phone["token"]},
            content=json.dumps({"workdir": str(child)}),
        )
        assert ok.status_code == 200

        # 桌面仍可切到其它存在的目录（测试用 tmp）
        desktop = _desktop_session(client, base, httpd)
        other = tmp_path / "elsewhere"
        other.mkdir()
        # elsewhere 仍在 workdir_root(=tmp_path) 下；用桌面切到 /tmp 若存在
        desk = client.patch(
            f"{base}/v1/settings",
            headers={"X-Lingshu-Token": desktop},
            content=json.dumps({"workdir": str(other)}),
        )
        assert desk.status_code == 200


# --- BUG-29 ---


def test_set_workdir_keeps_messages(tmp_path: Path) -> None:
    settings = Settings(workdir=tmp_path, model="m", api_key="")
    pairing = PairingStore(path=tmp_path / "companion.json")
    hub = LingshuHub(settings, mock=True, pairing=pairing, threads_path=tmp_path / "threads.json")
    tid = hub.create_thread("ctx")["id"]
    state = hub._get(tid)
    assert state is not None
    agent = hub._agent_for(state)
    agent.messages.append({"role": "user", "content": "记住苹果"})
    agent.messages.append({"role": "assistant", "content": "好的"})
    sub = tmp_path / "proj"
    sub.mkdir()
    hub.set_workdir(str(sub), from_desktop=True)
    assert state.agent is None
    assert state.saved_messages is not None
    rebuilt = hub._agent_for(state)
    assert any(m.get("content") == "记住苹果" for m in rebuilt.messages)


# --- BUG-32 ---


def test_parse_pair_uri_edges() -> None:
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri("lingshu://pair?host=1.2.3.4&port=abc&invite=AB12CD")
    parsed = parse_pair_uri("lingshu://pair?host=1.2.3.4&port=17820&invite=AB12CD#frag")
    assert parsed["invite"] == "AB12CD"


# --- BUG-37 ---


def test_login_ignores_xff_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LINGSHU_TRUST_PROXY", raising=False)
    accounts = AccountStore(tmp_path / "a.db", b"x" * 32)
    accounts.register("u@example.com", "password123")
    app = create_app(accounts, root=tmp_path / "work", mock=True, sandbox=False)
    client = TestClient(app)
    for i in range(LOGIN_FREE_ATTEMPTS):
        res = client.post(
            "/api/auth/login",
            json={"email": "u@example.com", "password": "wrong"},
            headers={"X-Forwarded-For": f"1.1.1.{i}"},
        )
        assert res.status_code in {400, 429}
    # 再换 XFF 仍应被同一来源（真实 client）锁定或邮箱上限拦住
    locked = client.post(
        "/api/auth/login",
        json={"email": "u@example.com", "password": "wrong"},
        headers={"X-Forwarded-For": "9.9.9.9"},
    )
    assert locked.status_code == 429
    accounts.close()


def test_login_email_cap_across_sources(tmp_path: Path) -> None:
    accounts = AccountStore(tmp_path / "a.db", b"x" * 32)
    accounts.register("v@example.com", "password123")
    for i in range(LOGIN_EMAIL_FREE_ATTEMPTS):
        with pytest.raises(Exception):
            accounts.login("v@example.com", "wrong", source=f"src-{i}")
    with pytest.raises(LoginLockedError):
        accounts.login("v@example.com", "wrong", source="src-new")
    # 错误密码仍被邮箱上限拦住；正确密码不受影响
    user = accounts.login("v@example.com", "password123", source="src-legit")
    assert user.email == "v@example.com"
    accounts.close()


def test_trust_proxy_uses_xff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LINGSHU_TRUST_PROXY", "1")
    accounts = AccountStore(tmp_path / "a.db", b"x" * 32)
    accounts.register("p@example.com", "password123")
    app = create_app(accounts, root=tmp_path / "work", mock=True, sandbox=False)
    client = TestClient(app)
    for _ in range(LOGIN_FREE_ATTEMPTS):
        client.post(
            "/api/auth/login",
            json={"email": "p@example.com", "password": "wrong"},
            headers={"X-Forwarded-For": "8.8.8.8"},
        )
    # 不同 XFF 在信任代理时应视为不同来源（直到邮箱上限）
    other = client.post(
        "/api/auth/login",
        json={"email": "p@example.com", "password": "wrong"},
        headers={"X-Forwarded-For": "1.2.3.4"},
    )
    assert other.status_code == 400
    accounts.close()

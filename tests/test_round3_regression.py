"""第三轮回归：BUG-40/19/32/26 遗留/41、accounts.db 权限等。"""

from __future__ import annotations

import json
import os
import threading
import time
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
from lingshu.hub import LingshuHub
from lingshu.pairing import PairingStore
from lingshu.safety import inspect_shell, normalize_command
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


def _desktop_session(client: httpx.Client, base: str) -> str:
    page = client.get(f"{base}/app/")
    assert page.status_code == 200
    boot = client.get(f"{base}/v1/desktop/bootstrap")
    assert boot.status_code == 200, boot.text
    return boot.json()["token"]


# --- BUG-40 ---


def test_normalize_strips_backslash_escapes() -> None:
    assert normalize_command(r"r\m -rf sub") == "rm -rf sub"
    assert normalize_command(r"\rm -rf /") == "rm -rf /"


def test_deny_backslash_root_rm() -> None:
    for cmd in [r"r\m -r -f /", r"\rm -rf /", r"r\m -rf /"]:
        result = inspect_shell(cmd)
        assert not result.allowed, cmd
        assert "拒绝" in result.reason


def test_confirm_bypass_equivalents() -> None:
    cases = [
        r"r\m -rf sub",
        "echo cm0gLXJmIC4= | base64 -d | sh",
        'python -c "import os; os.remove(\'a\')"',
        'ruby -e "File.delete(\'a\')"',
        "shred -u important",
        r"find . -exec shred -u {} \;",
        "echo x 1> important",
        ": >| important",
        "chmod 000 important",
        "chmod -R 000 .",
        "git checkout .",
        "rsync -a --delete empty/ .",
    ]
    for cmd in cases:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert result.needs_confirm, f"expected confirm: {cmd}"


def test_previous_confirm_and_deny_still_hold() -> None:
    for cmd in ["rm -r -f '/'", 'rm -r -f "/"', "rm -rf ~", "rm -rf $HOME"]:
        result = inspect_shell(cmd)
        assert not result.allowed, cmd
    for cmd in [
        "dd if=/dev/zero of=file",
        "cp /dev/null file",
        "echo a | tee f",
        'node -e "fs.rmSync(\'x\')"',
        "mv file /tmp/",
    ]:
        result = inspect_shell(cmd)
        assert result.allowed and result.needs_confirm, cmd


def test_readonly_not_flagged() -> None:
    for cmd in ["ls -la", "git status", "echo hi", "cp a b"]:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert not result.needs_confirm, cmd


# --- BUG-19 ---


def test_email_cap_does_not_lock_correct_password(tmp_path: Path) -> None:
    accounts = AccountStore(tmp_path / "a.db", b"x" * 32)
    accounts.register("v@example.com", "password123")
    for i in range(LOGIN_EMAIL_FREE_ATTEMPTS):
        with pytest.raises(Exception):
            accounts.login("v@example.com", "wrong", source=f"src-{i}")
    with pytest.raises(LoginLockedError):
        accounts.login("v@example.com", "wrong", source="src-new")
    # 持有正确密码的用户不被锁在门外
    user = accounts.login("v@example.com", "password123", source="src-legit")
    assert user.email == "v@example.com"
    accounts.close()


def test_login_still_ignores_xff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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
    locked = client.post(
        "/api/auth/login",
        json={"email": "u@example.com", "password": "wrong"},
        headers={"X-Forwarded-For": "9.9.9.9"},
    )
    assert locked.status_code == 429
    # 正确密码仍可登录
    ok = client.post(
        "/api/auth/login",
        json={"email": "u@example.com", "password": "password123"},
        headers={"X-Forwarded-For": "9.9.9.9"},
    )
    assert ok.status_code == 200
    accounts.close()


# --- BUG-32 ---


def test_pair_uri_empty_port_defaults() -> None:
    parsed = parse_pair_uri("lingshu://pair?host=1.2.3.4&port=&invite=AB12CD")
    assert parsed["port"] == 17820
    assert parsed["host"] == "1.2.3.4"


def test_pair_uri_json_invalid_port_string_rejected() -> None:
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri('{"host":"1.2.3.4","port":"abc","invite":"AB12CD"}')


def test_pair_uri_bad_host_percent_encoding() -> None:
    with pytest.raises(ValueError, match="缺少 host"):
        parse_pair_uri("lingshu://pair?host=%zz&port=17820&invite=AB12CD")


def test_pair_uri_previous_edges_unchanged() -> None:
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri("lingshu://pair?host=1.2.3.4&port=abc&invite=AB12CD")
    parsed = parse_pair_uri("lingshu://pair?host=1.2.3.4&port=17820&invite=AB12CD#frag")
    assert parsed["invite"] == "AB12CD"
    parsed2 = parse_pair_uri("lingshu://pair?host=1.2.3.4&port=17820&invite=AB12CD&x=%zz")
    assert parsed2["invite"] == "AB12CD"
    assert parsed2["port"] == 17820


# --- BUG-26 遗留 ---


def test_bootstrap_rejects_default_port_origin(hub_server) -> None:
    _hub, base, port, _httpd = hub_server
    assert port != 80 and port != 443
    with httpx.Client(timeout=5.0) as client:
        page = client.get(f"{base}/app/")
        assert page.status_code == 200
        for origin in [
            "http://localhost",
            "http://127.0.0.1",
            "https://127.0.0.1",
            "http://[::1]",
            "http://LOCALHOST",
            "http://localhost:80",
        ]:
            res = client.get(f"{base}/v1/desktop/bootstrap", headers={"Origin": origin})
            assert res.status_code == 403, origin
            assert "access-control-allow-origin" not in {k.lower() for k in res.headers.keys()}

        # 无 cookie 仍 403；同源带 cookie 200；Host 伪造仍拒绝
        bare = httpx.get(f"{base}/v1/desktop/bootstrap", timeout=5.0)
        assert bare.status_code == 403
        token = _desktop_session(client, base)
        assert token
        bad_host = client.get(f"{base}/v1/desktop/bootstrap", headers={"Host": "evil.example"})
        assert bad_host.status_code == 403


# --- BUG-41 ---


def test_threads_persist_real_running_status(tmp_path: Path) -> None:
    settings = Settings(workdir=tmp_path, model="m", api_key="")
    pairing = PairingStore(path=tmp_path / "companion.json")
    threads_path = tmp_path / "threads.json"
    hub = LingshuHub(settings, mock=True, pairing=pairing, threads_path=threads_path)
    tid = hub.create_thread("slow")["id"]
    state = hub._get(tid)
    assert state is not None
    with state.lock:
        state.status = "running"
    hub._persist_threads()
    data = json.loads(threads_path.read_text(encoding="utf-8"))
    saved = next(t for t in data["threads"] if t["id"] == tid)
    assert saved["status"] == "running"
    assert (threads_path.stat().st_mode & 0o777) == 0o600
    assert "password" not in threads_path.read_text(encoding="utf-8").lower()

    # 加载时转为 error
    hub2 = LingshuHub(settings, mock=True, pairing=pairing, threads_path=threads_path)
    got = hub2.get_thread(tid)
    assert got is not None
    assert got["status"] == "error"


def test_cloud_tasks_persist_real_running_status(tmp_path: Path) -> None:
    accounts = AccountStore(tmp_path / "accounts.db", b"x" * 32)
    user = accounts.register("t@example.com", "password123")
    persist = tmp_path / "tasks.json"
    runner = TaskRunner(accounts, root=tmp_path / "work", mock=True, sandbox=False, persist_path=persist)

    # 直接构造 running 任务并持久化，避免等真实跑完
    from lingshu.cloud import TaskState

    task = TaskState(id="abc123", user_id=user.id, prompt="慢任务", status="running")
    with runner._lock:
        runner._tasks[task.id] = task
    runner._persist_tasks()
    data = json.loads(persist.read_text(encoding="utf-8"))
    saved = next(t for t in data["tasks"] if t["id"] == task.id)
    assert saved["status"] == "running"
    assert (persist.stat().st_mode & 0o777) == 0o600

    runner2 = TaskRunner(accounts, root=tmp_path / "work", mock=True, sandbox=False, persist_path=persist)
    listed = runner2.list_for(user.id)
    assert any(t["id"] == task.id and t["status"] == "error" for t in listed)
    accounts.close()


# --- accounts.db 600 ---


def test_accounts_db_mode_600(tmp_path: Path) -> None:
    db = tmp_path / "accounts.db"
    db.write_text("")  # 已存在的库也要收紧
    os.chmod(db, 0o644)
    accounts = AccountStore(db, b"x" * 32)
    assert (db.stat().st_mode & 0o777) == 0o600
    accounts.close()

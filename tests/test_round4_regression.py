"""第四轮回归：BUG-42/44/45/43 与 [::1] 回环显示。"""

from __future__ import annotations

import threading
from pathlib import Path

import httpx
import pytest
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


def _desktop_session(client: httpx.Client, base: str) -> str:
    page = client.get(f"{base}/app/")
    assert page.status_code == 200
    boot = client.get(f"{base}/v1/desktop/bootstrap")
    assert boot.status_code == 200, boot.text
    return boot.json()["token"]


# --- BUG-42：危险命令默认需确认；开发命令放行 ---


def test_bug42_bypass_forms_need_confirm() -> None:
    cases = [
        "$(echo cm0= | base64 -d) -rf victim",
        "$(echo cm0= | base64 --decode) -rf victim",
        "eval $(echo cm0gLXJmIHZpY3RpbQ== | base64 -d)",
        "$(echo n | tr n r)m -rf victim",
        "python3 -c \"__import__('os').remove('keep.txt')\"",
        "python3 -c \"from os import remove; remove('keep.txt')\"",
        "python3 -c \"import os; getattr(os,'remove')('keep.txt')\"",
        "python3 -c \"open('keep.txt','w').close()\"",
        "python3 -c \"import os; os.truncate('keep.txt', 0)\"",
        "node -e \"require('fs').writeFileSync('keep.txt','')\"",
        "node -e \"require('fs').truncateSync('keep.txt',0)\"",
        "install /dev/null f.txt",
        "sed -i d keep.txt",
        ":>keep.txt",
        "tar --remove-files -cf /dev/null victim",
        "bash script.sh",
        "git checkout -f .",
        "git switch -f main",
        "git stash drop",
        "git stash clear",
        "git branch -D tmp",
    ]
    for cmd in cases:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert result.needs_confirm, f"expected confirm: {cmd}"
    # 脚本文件内容无法静态检查：python script.py 按正常开发白名单放行（见 PR 说明）
    allowed_script = inspect_shell("python3 keep_script.py")
    assert allowed_script.allowed and not allowed_script.needs_confirm


def test_bug42_previous_denies_and_confirms_hold() -> None:
    for cmd in [r"r\m -r -f /", "rm -rf /", "rm -r -f /"]:
        result = inspect_shell(cmd)
        assert not result.allowed, cmd
    for cmd in [
        r"r\m -rf sub",
        "echo cm0gLXJmIC4= | base64 -d | sh",
        'python -c "import os; os.remove(\'a\')"',
        "shred -u important",
        "chmod 000 important",
        "git checkout .",
        "rsync -a --delete empty/ .",
        "dd if=/dev/zero of=file",
        "cp /dev/null file",
        "echo a | tee f",
        'node -e "fs.rmSync(\'x\')"',
        "mv file /tmp/",
    ]:
        result = inspect_shell(cmd)
        assert result.allowed and result.needs_confirm, cmd


def test_bug42_env_and_awk_wrappers_need_confirm() -> None:
    for cmd in [
        "env rm -rf sub",
        "env -i rm -rf sub",
        "env /bin/rm -rf sub",
        "ENV rm -rf sub",
        "env -S 'rm -rf sub'",
        "env --split-string='rm -rf sub'",
        "env --split-string 'rm -rf sub'",
        "env -S 'env rm -rf sub'",
        'awk \'BEGIN{system("rm x")}\'',
        "awk '{print | \"rm x\"}'",
    ]:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert result.needs_confirm, f"expected confirm: {cmd}"
    # 灾难目标仍拒绝（含 -S 粘连/带空格）
    for cmd in [
        "env rm -rf /",
        "env rm -rf ~",
        "ENV rm -rf /",
        "env -S'rm -rf /'",
        "env -S 'rm -rf /'",
        "env -S 'rm -rf ~'",
        "env --split-string='rm -rf /'",
    ]:
        result = inspect_shell(cmd)
        assert not result.allowed, cmd
    # 正常 env / 简单 awk 仍放行
    for cmd in [
        "env",
        "env FOO=1 ls",
        "env PATH=/usr/bin ls",
        "env -u FOO ls",
        "env -S 'echo hi'",
        "awk '{print $1}'",
    ]:
        result = inspect_shell(cmd)
        assert result.allowed and not result.needs_confirm, cmd


def test_bug42_dev_commands_still_pass() -> None:
    cases = [
        "pytest",
        "pytest -q",
        "python -m pytest",
        "git commit -m 'msg'",
        "git commit -am 'msg'",
        "npm install",
        "npm ci",
        "python script.py",
        "npm run build",
        "npm test",
        "git add .",
        "git push",
        "pip install -r requirements.txt",
        "cargo build",
        "go test ./...",
        # make/mvn/gradle 构建文件不可见，第五轮改为默认需确认（见 test_round5）
        "ruff check .",
        "black .",
        "git pull",
        "uv sync",
        "poetry install",
        "ls",
        "cat README.md",
        "grep foo bar",
        "git diff",
        "git log",
        "git stash",
        "curl https://example.com",
        "docker build .",
        "echo hello > /dev/null",
        "ls 2>/dev/null",
        "ls -la",
        "git status",
        "echo hi",
        "cp a b",
        "find . -name '*.py'",
    ]
    for cmd in cases:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert not result.needs_confirm, f"should allow without confirm: {cmd}"


def test_bug42_cloud_agent_auto_approve_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    accounts = AccountStore(tmp_path / "a.db", b"x" * 32)
    user = accounts.register("c@example.com", "password123")
    captured: dict[str, bool] = {}

    class FakeAgent:
        def __init__(self, settings, llm, **kwargs):
            captured["auto_approve"] = bool(kwargs.get("auto_approve"))
            self.ctx_auto = captured["auto_approve"]

        def ask(self, prompt):
            from types import SimpleNamespace

            return SimpleNamespace(text="ok")

    monkeypatch.setattr("lingshu.cloud.Agent", FakeAgent)

    # sandbox=False → 不应自动放行
    runner = TaskRunner(accounts, root=tmp_path / "work", mock=True, sandbox=False)
    from lingshu.cloud import TaskState

    task = TaskState(id="t1", user_id=user.id, prompt="hi", status="queued")
    runner._run(task)
    assert captured.get("auto_approve") is False

    # 强制 sandbox=True（绕过 mock 关闭沙箱）以验证有沙箱时放行
    runner2 = TaskRunner(accounts, root=tmp_path / "work", mock=False, sandbox=True)
    runner2.mock = True  # 走 mock llm 分支但仍保留 sandbox 标志
    # 重新设置：TaskRunner 在 __init__ 里 sandbox = sandbox and not mock
    runner2.sandbox = True
    task2 = TaskState(id="t2", user_id=user.id, prompt="hi", status="queued")
    # mock=False 路径需要 api key；改为直接调用时提供 mock llm 路径
    runner2.mock = True
    runner2._run(task2)
    assert captured.get("auto_approve") is True
    accounts.close()


# --- BUG-44：正确登录不清空按邮箱失败计数 ---


def test_bug44_correct_login_keeps_email_failure_count(tmp_path: Path) -> None:
    accounts = AccountStore(tmp_path / "a.db", b"x" * 32)
    accounts.register("v@example.com", "password123")
    # 轮换来源错 25 次
    for i in range(25):
        with pytest.raises(Exception):
            accounts.login("v@example.com", "wrong", source=f"src-{i}")
    # 正确登录成功，且不应清零邮箱计数
    user = accounts.login("v@example.com", "password123", source="legit")
    assert user.email == "v@example.com"
    assert accounts._email_failures.get("v@example.com") == 25
    # 再错若干次，累计到邮箱上限应 429
    remaining = LOGIN_EMAIL_FREE_ATTEMPTS - 25
    for i in range(remaining - 1):
        with pytest.raises(Exception) as exc:
            accounts.login("v@example.com", "wrong", source=f"more-{i}")
        assert not isinstance(exc.value, LoginLockedError)
    with pytest.raises(LoginLockedError):
        accounts.login("v@example.com", "wrong", source="final")
    # 正确密码在邮箱锁定后仍可登录
    user2 = accounts.login("v@example.com", "password123", source="legit2")
    assert user2.email == "v@example.com"
    accounts.close()


def test_bug44_source_lock_cleared_but_email_cap_remains(tmp_path: Path) -> None:
    accounts = AccountStore(tmp_path / "a.db", b"x" * 32)
    accounts.register("u@example.com", "password123")
    for _ in range(LOGIN_FREE_ATTEMPTS):
        with pytest.raises(Exception):
            accounts.login("u@example.com", "wrong", source="same")
    with pytest.raises(LoginLockedError):
        accounts.login("u@example.com", "wrong", source="same")
    # 正确登录解除该来源锁定
    accounts.login("u@example.com", "password123", source="same")
    # 同一来源再错，从 400 重新计；邮箱计数仍保留
    assert accounts._email_failures.get("u@example.com") >= LOGIN_FREE_ATTEMPTS
    with pytest.raises(Exception) as exc:
        accounts.login("u@example.com", "wrong", source="same")
    assert not isinstance(exc.value, LoginLockedError)
    accounts.close()


# --- BUG-45：配对 URI 边界对齐 ---


def test_bug45_host_plus_preserved() -> None:
    parsed = parse_pair_uri("lingshu://pair?host=a+b&port=17820&invite=AB12CD")
    assert parsed["host"] == "a+b"


def test_bug45_illegal_utf8_host_rejected() -> None:
    for host in ("%C3%28", "%FF"):
        with pytest.raises(ValueError, match="缺少 host"):
            parse_pair_uri(f"lingshu://pair?host={host}&port=17820&invite=AB12CD")


def test_bug45_json_port_bool_and_float_rejected() -> None:
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri('{"host":"1.2.3.4","port":true,"invite":"AB12CD"}')
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri('{"host":"1.2.3.4","port":17820.5,"invite":"AB12CD"}')


def test_bug45_plus_and_underscore_port_rejected() -> None:
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri("lingshu://pair?host=1.2.3.4&port=+17820&invite=AB12CD")
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri("lingshu://pair?host=1.2.3.4&port=1_7820&invite=AB12CD")


def test_bug45_json_edges_aligned() -> None:
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri('{"host":"1.2.3.4","port":-5,"invite":"AB12CD"}')
    parsed = parse_pair_uri('{"host":"1.2.3.4","port":" 17820 ","invite":"AB12CD"}')
    assert parsed["port"] == 17820
    parsed2 = parse_pair_uri('{"host":123,"port":17820,"invite":"AB12CD"}')
    assert parsed2["host"] == "123"
    with pytest.raises(ValueError):
        parse_pair_uri('{"host":"1.2.3.4",note":"port":"abc","invite":"AB12CD"}')
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri('{"host":"1.2.3.4","port":17820,"invite":"AB12CD","port":"abc"}')


def test_bug45_previous_round3_still_hold() -> None:
    parsed = parse_pair_uri("lingshu://pair?host=1.2.3.4&port=&invite=AB12CD")
    assert parsed["port"] == 17820
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri('{"host":"1.2.3.4","port":"abc","invite":"AB12CD"}')
    with pytest.raises(ValueError, match="缺少 host"):
        parse_pair_uri("lingshu://pair?host=%zz&port=17820&invite=AB12CD")


# --- BUG-43：非 http(s) Origin ---


def test_bug43_reject_non_http_origin(hub_server) -> None:
    _hub, base, port, _httpd = hub_server
    with httpx.Client(timeout=5.0) as client:
        _desktop_session(client, base)
        for origin in [
            "ftp://localhost",
            "file://localhost",
            "ws://localhost",
            f"ftp://localhost:{port}",
            "ftp://127.0.0.1",
        ]:
            res = client.get(f"{base}/v1/desktop/bootstrap", headers={"Origin": origin})
            assert res.status_code == 403, origin
            assert "access-control-allow-origin" not in {k.lower() for k in res.headers.keys()}

        # 同源 http 仍 200；不带端口本机仍 403；无 cookie 403
        ok = client.get(
            f"{base}/v1/desktop/bootstrap",
            headers={"Origin": f"http://127.0.0.1:{port}"},
        )
        assert ok.status_code == 200
        assert "access-control-allow-origin" not in {k.lower() for k in ok.headers.keys()}
        bare = httpx.get(f"{base}/v1/desktop/bootstrap", timeout=5.0)
        assert bare.status_code == 403


# --- [::1] 回环 ---


def test_bracket_loopback_display_host() -> None:
    assert display_host_for_bind("::1") == "127.0.0.1"
    assert display_host_for_bind("[::1]") == "127.0.0.1"
    assert display_host_for_bind("127.0.0.1") == "127.0.0.1"
    assert display_host_for_bind("localhost") == "127.0.0.1"

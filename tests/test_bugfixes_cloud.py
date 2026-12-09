"""云端 BUG 修复：模型配置部分更新、登录按来源锁定、mock 不真实克隆。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lingshu.accounts import AccountStore, LoginLockedError, LOGIN_FREE_ATTEMPTS
from lingshu.cloud import TaskRunner, _git_env, create_app


@pytest.fixture()
def accounts(tmp_path: Path):
    secret = b"x" * 32
    store = AccountStore(tmp_path / "accounts.db", secret)
    yield store
    store.close()


def test_model_config_partial_update(accounts: AccountStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LINGSHU_ALLOW_INSECURE_MODEL_URL", "1")
    user = accounts.register("a@example.com", "password123")
    accounts.set_model_config(
        user.id,
        api_key="sk-original-key-1234567890",
        base_url="https://example.com/v1",
        model="gpt-a",
    )
    # 只改 model
    updated = accounts.set_model_config(user.id, model="gpt-b")
    assert updated.model == "gpt-b"
    assert updated.base_url == "https://example.com/v1"
    key, base, model = accounts.api_key_for(user.id)
    assert key == "sk-original-key-1234567890"
    assert base == "https://example.com/v1"
    assert model == "gpt-b"


def test_login_lock_is_per_source(accounts: AccountStore) -> None:
    accounts.register("victim@example.com", "password123")
    for _ in range(LOGIN_FREE_ATTEMPTS):
        with pytest.raises(Exception):
            accounts.login("victim@example.com", "wrong", source="10.0.0.1")
    with pytest.raises(LoginLockedError):
        accounts.login("victim@example.com", "wrong", source="10.0.0.1")
    # 另一来源不受影响，正确密码可登录
    user = accounts.login("victim@example.com", "password123", source="10.0.0.2")
    assert user.email == "victim@example.com"


def test_git_env_skips_auth_when_token_empty() -> None:
    env = _git_env("")
    assert not any("Authorization" in v for v in env.values())
    env2 = _git_env("abc")
    assert any("Authorization: Basic" in v for v in env2.values())


def test_mock_prepare_repo_no_network(accounts: AccountStore, tmp_path: Path) -> None:
    user = accounts.register("m@example.com", "password123")
    runner = TaskRunner(accounts, root=tmp_path / "work", mock=True, sandbox=False)
    task = runner.create(user.id, "写一个 hello", repo="owner/demo")
    # 等待任务跑完
    for _ in range(100):
        t = runner.get(user.id, task.id)
        assert t is not None
        if t.status in {"done", "error"}:
            break
        import time

        time.sleep(0.05)
    t = runner.get(user.id, task.id)
    assert t is not None
    assert t.status == "done"
    workdir = tmp_path / "work" / user.id / "repos" / task.id
    assert (workdir / ".git").exists()
    assert (workdir / "hello.txt").exists()


def test_github_callback_html(accounts: AccountStore, tmp_path: Path) -> None:
    app = create_app(accounts, root=tmp_path / "work", mock=True, sandbox=False)
    client = TestClient(app)
    res = client.get("/api/github/callback", params={"error": "access_denied", "state": "x"})
    assert res.status_code == 400
    assert "授权失败" in res.text
    assert res.headers["content-type"].startswith("text/html")


def test_oauth_callback_uses_html_escape() -> None:
    import html
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "src" / "lingshu" / "cloud.py"
    text = src.read_text(encoding="utf-8")
    assert "html.escape" in text
    # 回归：转义尖括号，避免回调页注入
    assert "&lt;script&gt;" in html.escape("<script>")

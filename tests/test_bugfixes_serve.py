"""BUG 修复回归：审批 allow、events after、settings、配对锁定、事件截断、mock 模型名。"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import httpx
import pytest

from lingshu.config import Settings
from lingshu.hub import LingshuHub, PAIR_FREE_ATTEMPTS
from lingshu.llm import scripted_write_hello
from lingshu.pairing import PairingStore
from lingshu.serve import create_server


@pytest.fixture()
def hub_server(tmp_path: Path):
    settings = Settings(workdir=tmp_path, model="gpt-test", api_key="")
    pairing = PairingStore(path=tmp_path / "companion.json")
    hub = LingshuHub(settings, mock=True, pairing=pairing)
    httpd = create_server(hub, host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    httpd.listen_port = port
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        yield hub, base, port
    finally:
        httpd.shutdown()
        httpd.server_close()


def _token(hub: LingshuHub) -> str:
    return hub.pairing.ensure_desktop_token()


def test_status_returns_user_model_with_mock_flag(hub_server) -> None:
    hub, base, _port = hub_server
    with httpx.Client(timeout=5.0) as client:
        res = client.get(f"{base}/v1/status", headers={"X-Lingshu-Token": _token(hub)})
        assert res.status_code == 200
        body = res.json()
        assert body["model"] == "gpt-test"
        assert body["mock"] is True


def test_approval_requires_bool_allow(hub_server) -> None:
    hub, base, _port = hub_server
    token = _token(hub)
    # 放入一个待审批
    from lingshu.hub import PendingApproval

    approval = PendingApproval(id="appr1", thread_id="t1", reason="rm foo")
    hub.approvals[approval.id] = approval

    with httpx.Client(timeout=5.0) as client:
        missing = client.post(
            f"{base}/v1/approvals/appr1",
            headers={"X-Lingshu-Token": token},
            json={},
        )
        assert missing.status_code == 400
        assert "allow" in missing.json()["error"]
        assert not approval.event.is_set()

        bad = client.post(
            f"{base}/v1/approvals/appr1",
            headers={"X-Lingshu-Token": token},
            content=json.dumps({"allow": "false"}),
        )
        assert bad.status_code == 400
        assert not approval.event.is_set()

        ok = client.post(
            f"{base}/v1/approvals/appr1",
            headers={"X-Lingshu-Token": token},
            json={"allow": False},
        )
        assert ok.status_code == 200
        assert ok.json()["allowed"] is False
        assert approval.event.is_set()


def test_events_after_non_int_returns_400(hub_server) -> None:
    hub, base, _port = hub_server
    token = _token(hub)
    created = hub.create_thread("t")
    tid = created["id"]
    with httpx.Client(timeout=5.0) as client:
        res = client.get(
            f"{base}/v1/threads/{tid}/events",
            params={"after": "abc"},
            headers={"X-Lingshu-Token": token},
        )
        assert res.status_code == 400
        assert res.headers["content-type"].startswith("application/json")
        assert "after" in res.json()["error"]


def test_patch_settings_rejects_non_string_model(hub_server) -> None:
    hub, base, _port = hub_server
    token = _token(hub)
    with httpx.Client(timeout=5.0) as client:
        res = client.patch(
            f"{base}/v1/settings",
            headers={"X-Lingshu-Token": token},
            content=json.dumps({"model": ["a"]}),
        )
        assert res.status_code == 400
        assert "字符串" in res.json()["error"]
        assert hub.settings.model == "gpt-test"


def test_pair_lock_is_per_source(hub_server) -> None:
    hub, base, _port = hub_server
    # 直接测 hub：不同来源互不影响
    for _ in range(PAIR_FREE_ATTEMPTS):
        with pytest.raises(ValueError):
            hub.pair_device("!!!!!!", source="1.1.1.1")
    with pytest.raises(Exception):
        hub.pair_device("!!!!!!", source="1.1.1.1")
    # 另一来源仍可尝试（邀请码错误但不是锁定）
    with pytest.raises(ValueError) as exc:
        hub.pair_device("!!!!!!", source="2.2.2.2")
    assert "尝试过多" not in str(exc.value)


def test_events_mark_truncated(hub_server) -> None:
    hub, _base, _port = hub_server
    state_id = hub.create_thread("big")["id"]
    state = hub._get(state_id)
    assert state is not None
    for i in range(501):
        hub._push(state, "delta", {"text": str(i)})
    assert state.events_truncated is True
    assert len(state.events) == 400
    payload = hub.events_after(state_id, 0)
    assert payload is not None
    assert payload.get("truncated") is True
    assert payload["truncated_before_id"] > 0
    assert len(payload["events"]) == 400


def test_companion_json_mode_600(tmp_path: Path) -> None:
    path = tmp_path / "companion.json"
    store = PairingStore(path=path)
    store.redeem(store.invite, "phone")
    mode = path.stat().st_mode & 0o777
    assert mode == 0o600


def test_mock_llm_second_user_turn_still_calls_tool() -> None:
    client = scripted_write_hello()
    first = client.chat([{"role": "system", "content": "s"}, {"role": "user", "content": "写 hello"}])
    assert first.tool_calls
    # 模拟工具结果后再来一条用户消息
    second = client.chat(
        [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "写 hello"},
            {"role": "assistant", "content": "", "tool_calls": []},
            {"role": "tool", "content": "ok"},
            {"role": "assistant", "content": "done"},
            {"role": "user", "content": "再写一次"},
        ]
    )
    assert second.tool_calls

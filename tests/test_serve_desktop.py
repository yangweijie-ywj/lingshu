"""同伴 HTTP：桌面 bootstrap、连接信息、静态界面。"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import httpx
import pytest

from lingshu.config import Settings
from lingshu.hub import LingshuHub
from lingshu.pairing import PairingStore
from lingshu.serve import create_server


@pytest.fixture()
def hub_server(tmp_path: Path):
    settings = Settings(workdir=tmp_path, model="mock-model", api_key="")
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


def test_desktop_bootstrap_localhost_only(hub_server) -> None:
    hub, base, _port = hub_server
    with httpx.Client(timeout=5.0) as client:
        # 必须先打开桌面界面拿到 UI cookie
        page = client.get(f"{base}/app/")
        assert page.status_code == 200
        res = client.get(f"{base}/v1/desktop/bootstrap")
        assert res.status_code == 200
        data = res.json()
        assert data["token"] == hub.pairing.desktop_token
        assert data["mode"] == "desktop"

        # 用桌面 token 访问状态
        st = client.get(
            f"{base}/v1/status",
            headers={"X-Lingshu-Token": data["token"]},
        )
        assert st.status_code == 200
        body = st.json()
        assert body["model"] == "mock-model"
        assert body["mock"] is True


def test_connection_and_app_ui(hub_server) -> None:
    hub, base, port = hub_server
    token = hub.pairing.ensure_desktop_token()
    with httpx.Client(timeout=5.0) as client:
        conn = client.get(
            f"{base}/v1/connection",
            headers={"X-Lingshu-Token": token},
        )
        assert conn.status_code == 200
        body = conn.json()
        assert body["port"] == port
        assert body["invite"] == hub.invite
        assert "lingshu://pair?" in body["pair_uri"]

        page = client.get(f"{base}/app/")
        assert page.status_code == 200
        assert "灵枢" in page.text
        assert "手机遥控" in page.text

        js = client.get(f"{base}/app/app.js")
        assert js.status_code == 200
        assert "desktop/bootstrap" in js.text


def test_shared_threads_desktop_and_token(hub_server) -> None:
    hub, base, _port = hub_server
    desktop = hub.pairing.ensure_desktop_token()
    phone = hub.pair_device(hub.invite, "测试手机")
    with httpx.Client(timeout=5.0) as client:
        created = client.post(
            f"{base}/v1/threads",
            headers={"X-Lingshu-Token": desktop},
            json={"title": "桌面会话"},
        )
        assert created.status_code == 201
        tid = created.json()["id"]

        listed = client.get(
            f"{base}/v1/threads",
            headers={"X-Lingshu-Token": phone["token"]},
        )
        assert listed.status_code == 200
        ids = [t["id"] for t in listed.json()["threads"]]
        assert tid in ids


def test_patch_workdir(hub_server, tmp_path: Path) -> None:
    hub, base, _port = hub_server
    token = hub.pairing.ensure_desktop_token()
    new_dir = tmp_path / "proj"
    new_dir.mkdir()
    with httpx.Client(timeout=5.0) as client:
        res = client.patch(
            f"{base}/v1/settings",
            headers={"X-Lingshu-Token": token},
            content=json.dumps({"workdir": str(new_dir)}),
        )
        assert res.status_code == 200
        assert Path(res.json()["workdir"]) == new_dir.resolve()

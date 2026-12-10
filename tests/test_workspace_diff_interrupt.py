"""工作区按文件 diff 审阅 + 任务中断。"""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest

from lingshu.agent import Agent, AgentInterrupted
from lingshu.config import Settings
from lingshu.hub import LingshuHub
from lingshu.llm import ChatResult, ToolCall
from lingshu.pairing import PairingStore
from lingshu.serve import create_server
from lingshu.workspace_diff import collect_workspace_diff


def _git_init(root: Path) -> None:
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=root, check=True, capture_output=True)
    (root / "tracked.txt").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "tracked.txt"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)


@pytest.fixture()
def hub_server(tmp_path: Path):
    _git_init(tmp_path)
    settings = Settings(workdir=tmp_path, model="mock-model", api_key="")
    pairing = PairingStore(path=tmp_path / "companion.json")
    hub = LingshuHub(settings, mock=True, pairing=pairing, threads_path=tmp_path / "threads.json")
    httpd = create_server(hub, host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    httpd.listen_port = port
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        yield hub, base, port, tmp_path
    finally:
        httpd.shutdown()
        httpd.server_close()


def _token(hub: LingshuHub) -> str:
    return hub.pairing.ensure_desktop_token()


def test_collect_workspace_diff_includes_untracked_and_modified(tmp_path: Path) -> None:
    _git_init(tmp_path)
    (tmp_path / "tracked.txt").write_text("v2\n", encoding="utf-8")
    (tmp_path / "new_file.py").write_text("print('hi')\n", encoding="utf-8")

    payload = collect_workspace_diff(tmp_path)
    assert payload["is_git"] is True
    assert payload["error"] is None
    by_path = {f["path"]: f for f in payload["files"]}
    assert "tracked.txt" in by_path
    assert by_path["tracked.txt"]["status"] == "modified"
    assert "-v1" in by_path["tracked.txt"]["diff"] or "v1" in by_path["tracked.txt"]["diff"]
    assert "+v2" in by_path["tracked.txt"]["diff"] or "v2" in by_path["tracked.txt"]["diff"]
    assert "new_file.py" in by_path
    assert by_path["new_file.py"]["status"] == "untracked"
    assert "print('hi')" in by_path["new_file.py"]["diff"]
    assert "--- /dev/null" in by_path["new_file.py"]["diff"] or "new file" in by_path["new_file.py"]["diff"]


def test_collect_workspace_diff_from_subdirectory(tmp_path: Path) -> None:
    """工作目录是仓库子目录时，仍应按仓库根列出改动（含未跟踪）。"""
    _git_init(tmp_path)
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "sub.txt").write_text("old\n", encoding="utf-8")
    subprocess.run(["git", "add", "backend/sub.txt"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "add backend"], cwd=tmp_path, check=True, capture_output=True)

    (backend / "sub.txt").write_text("new\n", encoding="utf-8")
    (backend / "new.txt").write_text("fresh\n", encoding="utf-8")

    # 子目录下没有 .git，旧逻辑会误判
    assert not (backend / ".git").exists()

    payload = collect_workspace_diff(backend)
    assert payload["is_git"] is True
    assert payload["error"] is None
    assert Path(payload["git_root"]).resolve() == tmp_path.resolve()
    by_path = {f["path"]: f for f in payload["files"]}
    assert "backend/sub.txt" in by_path
    assert by_path["backend/sub.txt"]["status"] == "modified"
    assert "new" in by_path["backend/sub.txt"]["diff"]
    assert "backend/new.txt" in by_path
    assert by_path["backend/new.txt"]["status"] == "untracked"
    assert "fresh" in by_path["backend/new.txt"]["diff"]


def test_collect_workspace_diff_outside_git(tmp_path: Path) -> None:
    plain = tmp_path / "nogit"
    plain.mkdir()
    (plain / "a.txt").write_text("x\n", encoding="utf-8")
    payload = collect_workspace_diff(plain)
    assert payload["is_git"] is False
    assert payload["files"] == []
    assert "不是 git 仓库" in (payload["error"] or "")


def test_git_status_and_diff_tools_work_in_subdirectory(tmp_path: Path) -> None:
    import json

    from lingshu.tools import build_registry
    from lingshu.tools.base import ToolContext

    _git_init(tmp_path)
    sub = tmp_path / "pkg"
    sub.mkdir()
    (sub / "a.py").write_text("1\n", encoding="utf-8")
    subprocess.run(["git", "add", "pkg/a.py"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "pkg"], cwd=tmp_path, check=True, capture_output=True)
    (sub / "a.py").write_text("2\n", encoding="utf-8")

    ctx = ToolContext(workdir=sub, auto_approve=True)
    registry = build_registry()
    status = json.loads(registry.execute(ctx, "git_status", {}))
    assert status["ok"] is True
    assert "a.py" in status["output"] or "pkg/a.py" in status["output"]
    diff = json.loads(registry.execute(ctx, "git_diff", {}))
    assert diff["ok"] is True
    assert "2" in diff["output"] or "+2" in diff["output"]


def test_workspace_diff_http_endpoint(hub_server) -> None:
    hub, base, _port, workdir = hub_server
    (workdir / "extra.md").write_text("# extra\n", encoding="utf-8")
    token = _token(hub)
    with httpx.Client(timeout=5.0) as client:
        res = client.get(
            f"{base}/v1/workspace/diff",
            headers={"X-Lingshu-Token": token},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["is_git"] is True
        paths = [f["path"] for f in body["files"]]
        assert "extra.md" in paths
        extra = next(f for f in body["files"] if f["path"] == "extra.md")
        assert extra["status"] == "untracked"
        assert "extra" in extra["diff"]


def test_desktop_ui_mentions_diff_and_interrupt(hub_server) -> None:
    _hub, base, _port, _workdir = hub_server
    with httpx.Client(timeout=5.0) as client:
        page = client.get(f"{base}/app/")
        assert page.status_code == 200
        assert "btn-interrupt" in page.text
        assert "diff-file-list" in page.text
        js = client.get(f"{base}/app/app.js")
        assert js.status_code == 200
        assert "/v1/workspace/diff" in js.text
        assert "/interrupt" in js.text


def test_interrupt_idle_thread_rejected(hub_server) -> None:
    hub, base, _port, _workdir = hub_server
    token = _token(hub)
    with httpx.Client(timeout=5.0) as client:
        created = client.post(
            f"{base}/v1/threads",
            headers={"X-Lingshu-Token": token},
            json={"title": "idle"},
        )
        tid = created.json()["id"]
        bad = client.post(
            f"{base}/v1/threads/{tid}/interrupt",
            headers={"X-Lingshu-Token": token},
            json={},
        )
        assert bad.status_code == 400
        assert "没有正在运行" in bad.json()["error"]


def test_interrupt_running_task_returns_idle(hub_server) -> None:
    hub, base, _port, _workdir = hub_server
    token = _token(hub)

    # 慢速 mock：多步工具循环，便于中途中断
    class SlowClient:
        def __init__(self) -> None:
            self.n = 0

        def chat(self, messages, tools=None, on_text=None):
            self.n += 1
            time.sleep(0.35)
            if self.n < 6:
                args = '{"path":"slow.txt","content":"x\\n"}'
                return ChatResult(
                    content="",
                    tool_calls=[ToolCall(id=f"c{self.n}", name="write_file", arguments=args)],
                )
            if on_text:
                on_text("done")
            return ChatResult(content="done", tool_calls=[])

    # 替换 hub 创建 agent 时用的 mock：通过直接改 _agent_for 路径
    # 更简单：直接在 thread 上挂自定义 Agent
    with httpx.Client(timeout=10.0) as client:
        created = client.post(
            f"{base}/v1/threads",
            headers={"X-Lingshu-Token": token},
            json={"title": "slow"},
        )
        tid = created.json()["id"]
        state = hub._get(tid)
        assert state is not None

        slow = SlowClient()

        def confirm(_reason: str) -> bool:
            return True

        def on_event(kind: str, payload: dict) -> None:
            hub._push(state, kind, payload)

        state.agent = Agent(
            hub.settings,
            slow,
            confirm=confirm,
            auto_approve=True,
            on_event=on_event,
            should_cancel=lambda: state.cancel.is_set(),
        )

        posted = client.post(
            f"{base}/v1/threads/{tid}/messages",
            headers={"X-Lingshu-Token": token},
            json={"text": "慢慢跑"},
        )
        assert posted.status_code == 202
        # 等到进入 running
        deadline = time.time() + 3
        while time.time() < deadline:
            if hub._get(tid).status == "running":
                break
            time.sleep(0.05)

        interrupted = client.post(
            f"{base}/v1/threads/{tid}/interrupt",
            headers={"X-Lingshu-Token": token},
            json={},
        )
        assert interrupted.status_code == 200

        # 等到 idle + interrupted 事件
        deadline = time.time() + 5
        saw = False
        while time.time() < deadline:
            detail = client.get(
                f"{base}/v1/threads/{tid}",
                headers={"X-Lingshu-Token": token},
            ).json()
            kinds = [e["kind"] for e in detail.get("events") or []]
            if detail["status"] == "idle" and "interrupted" in kinds:
                saw = True
                break
            time.sleep(0.1)
        assert saw, "中断后应回到 idle 并产生 interrupted 事件"

        # 中断后可继续发指令
        again = client.post(
            f"{base}/v1/threads/{tid}/messages",
            headers={"X-Lingshu-Token": token},
            json={"text": "再来一次"},
        )
        assert again.status_code == 202


def test_agent_raises_on_cancel() -> None:
    settings = Settings(workdir=Path("."), max_iterations=3)

    class OnceClient:
        def chat(self, messages, tools=None, on_text=None):
            return ChatResult(content="hi", tool_calls=[])

    cancelled = {"v": True}
    agent = Agent(
        settings,
        OnceClient(),
        auto_approve=True,
        should_cancel=lambda: cancelled["v"],
    )
    with pytest.raises(AgentInterrupted):
        agent.ask("x")

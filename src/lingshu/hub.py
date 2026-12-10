"""电脑端会话中枢：线程、审批、事件流。手机 App 通过 serve 访问这里。"""

from __future__ import annotations

import json
import secrets
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lingshu.agent import Agent, AgentInterrupted
from lingshu.config import Settings
from lingshu.llm import LLMClient, LLMError, OpenAICompatClient, scripted_write_hello
from lingshu.pairing import PairingStore
from lingshu.prompts import SYSTEM_PROMPT
from lingshu.redact import redact_text
from lingshu.workspace_diff import collect_workspace_diff


PAIR_FREE_ATTEMPTS = 5
PAIR_MAX_BACKOFF = 300.0
MAX_MODEL_LEN = 200


class PairLockedError(ValueError):
    """邀请码猜测过于频繁，暂时拒绝配对。"""


def local_ipv4() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def _is_loopback_bind(host: str) -> bool:
    h = (host or "").strip().lower()
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    return h in {"127.0.0.1", "::1", "localhost"}


def display_host_for_bind(bind_host: str) -> str:
    """二维码/连接信息用的 host：回环绑定时用 127.0.0.1，全网卡绑定时用局域网 IP。"""
    h = (bind_host or "").strip()
    if not h or h in {"0.0.0.0", "::"}:
        return local_ipv4()
    if _is_loopback_bind(h):
        return "127.0.0.1"
    return h


@dataclass
class HubEvent:
    id: int
    kind: str
    payload: dict[str, Any]
    ts: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "ts": self.ts, "payload": self.payload}


@dataclass
class PendingApproval:
    id: str
    thread_id: str
    reason: str
    event: threading.Event = field(default_factory=threading.Event)
    allowed: bool = False


@dataclass
class ThreadState:
    id: str
    title: str
    created_at: float
    status: str = "idle"
    agent: Agent | None = None
    events: list[HubEvent] = field(default_factory=list)
    seq: int = 0
    events_truncated: bool = False
    truncated_before_id: int = 0
    saved_messages: list[dict[str, Any]] | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)
    waiters: list[threading.Event] = field(default_factory=list)
    cancel: threading.Event = field(default_factory=threading.Event)


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    tmp.replace(path)
    try:
        path.chmod(0o600)
    except OSError:
        pass


class LingshuHub:
    def __init__(
        self,
        settings: Settings,
        *,
        mock: bool = False,
        token: str | None = None,
        pairing: PairingStore | None = None,
        threads_path: Path | None = None,
    ) -> None:
        self.settings = settings
        self.mock = mock
        self.pairing = pairing or PairingStore()
        self._extra_tokens = [token] if token else []
        self.threads: dict[str, ThreadState] = {}
        self.approvals: dict[str, PendingApproval] = {}
        self._lock = threading.Lock()
        # 启动时的工作目录作为手机端可切换范围的根（桌面可放宽）
        self.workdir_root = Path(settings.workdir).expanduser().resolve()
        # 配对失败锁定按来源（如客户端 IP），避免一人输错锁死所有人
        self._pair_failures: dict[str, int] = {}
        self._pair_locked_until: dict[str, float] = {}
        self.threads_path = threads_path or (self.pairing.path.parent / "threads.json")
        self._load_threads()

    @property
    def invite(self) -> str:
        return self.pairing.invite

    @property
    def token(self) -> str:
        """兼容旧测试：显式传入的 token，否则为邀请码。"""
        return self._extra_tokens[0] if self._extra_tokens else self.pairing.invite

    def check_token(self, provided: str) -> bool:
        got = (provided or "").strip()
        if self.pairing.check_token(got):
            return True
        for token in self._extra_tokens:
            if token and len(token) == len(got) and secrets.compare_digest(token, got):
                return True
        return False

    def is_desktop_token(self, provided: str) -> bool:
        got = (provided or "").strip()
        desk = self.pairing.desktop_token
        return bool(desk and got and len(desk) == len(got) and secrets.compare_digest(desk, got))

    def pair_device(self, invite: str, name: str = "", *, source: str = "unknown") -> dict[str, Any]:
        key = (source or "unknown").strip() or "unknown"
        with self._lock:
            now = time.time()
            locked_until = self._pair_locked_until.get(key, 0.0)
            if now < locked_until:
                wait = int(locked_until - now) + 1
                raise PairLockedError(f"邀请码尝试过多，请 {wait} 秒后再试")
        try:
            device = self.pairing.redeem(invite, name)
        except ValueError:
            with self._lock:
                failures = self._pair_failures.get(key, 0) + 1
                self._pair_failures[key] = failures
                if failures >= PAIR_FREE_ATTEMPTS:
                    backoff = min(2 ** (failures - PAIR_FREE_ATTEMPTS), PAIR_MAX_BACKOFF)
                    self._pair_locked_until[key] = time.time() + backoff
            raise
        with self._lock:
            self._pair_failures.pop(key, None)
            self._pair_locked_until.pop(key, None)
        return {"device_id": device.id, "name": device.name, "token": device.token}

    def status(self) -> dict[str, Any]:
        return {
            "brand": "灵枢",
            "workdir": str(self.settings.workdir),
            "model": self.settings.model,
            "mock": self.mock,
            "base_url": self.settings.base_url,
            "has_api_key": self.mock or self.settings.has_api_key,
            "thread_count": len(self.threads),
            "device_count": len(self.pairing.devices),
            "host": local_ipv4(),
            "invite": self.invite,
            "phone_control_enabled": True,
        }

    def connection_info(self, *, port: int, bind_host: str = "0.0.0.0") -> dict[str, Any]:
        from lingshu.connection import connection_payload

        host = display_host_for_bind(bind_host)
        payload = connection_payload(
            host=host,
            port=port,
            invite=self.invite,
            workdir=str(self.settings.workdir),
            model=self.settings.model,
            device_count=len(self.pairing.devices),
            phone_enabled=True,
        )
        if _is_loopback_bind(bind_host):
            payload["hint"] = (
                "当前仅监听本机（127.0.0.1）。手机需 USB + phone-link（adb reverse）后扫码；"
                "局域网请用 --host 0.0.0.0 启动。"
            )
            payload["loopback_only"] = True
        else:
            payload["loopback_only"] = False
        return payload

    def set_workdir(self, workdir: str, *, from_desktop: bool = False) -> dict[str, Any]:
        path = Path(workdir).expanduser().resolve()
        if not path.is_dir():
            raise ValueError(f"工作目录不存在：{path}")
        if not from_desktop:
            # 手机端只能切到启动目录及其子目录，防止扩大到 / 或 /etc
            try:
                path.relative_to(self.workdir_root)
            except ValueError as exc:
                raise ValueError(
                    f"手机端只能在启动工作目录内切换（根：{self.workdir_root}）"
                ) from exc
        self.settings.workdir = path
        # 保留历史消息，重建 Agent 时还原（避免切换目录后失忆）
        with self._lock:
            for state in self.threads.values():
                with state.lock:
                    if state.agent is not None:
                        state.saved_messages = list(state.agent.messages)
                    state.agent = None
        self._persist_threads()
        return self.status()

    def list_threads(self) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self.threads.values())
        return [self._thread_summary(t) for t in sorted(items, key=lambda x: x.created_at, reverse=True)]

    def create_thread(self, title: str = "") -> dict[str, Any]:
        tid = uuid.uuid4().hex[:12]
        state = ThreadState(
            id=tid,
            title=(title or "新会话").strip() or "新会话",
            created_at=time.time(),
        )
        with self._lock:
            self.threads[tid] = state
        self._persist_threads()
        return self._thread_summary(state)

    def get_thread(self, tid: str) -> dict[str, Any] | None:
        state = self._get(tid)
        if state is None:
            return None
        with state.lock:
            events = [e.as_dict() for e in state.events]
            summary = self._thread_summary(state)
            truncated = state.events_truncated
            truncated_before_id = state.truncated_before_id
        summary["events"] = events
        if truncated:
            summary["truncated"] = True
            summary["truncated_before_id"] = truncated_before_id
        with self._lock:
            pending = [a for a in self.approvals.values() if a.thread_id == tid and not a.event.is_set()]
        summary["approvals"] = [{"id": a.id, "reason": a.reason} for a in pending]
        return summary

    def events_after(self, tid: str, after: int) -> dict[str, Any] | None:
        state = self._get(tid)
        if state is None:
            return None
        with state.lock:
            return self._events_payload(state, after)

    def wait_events(self, tid: str, after: int, timeout: float = 25.0) -> dict[str, Any] | None:
        state = self._get(tid)
        if state is None:
            return None
        ready = threading.Event()
        with state.lock:
            payload = self._events_payload(state, after)
            if payload["events"]:
                return payload
            state.waiters.append(ready)
        ready.wait(timeout=timeout)
        with state.lock:
            if ready in state.waiters:
                state.waiters.remove(ready)
            return self._events_payload(state, after)

    @staticmethod
    def _events_payload(state: ThreadState, after: int) -> dict[str, Any]:
        events = [e.as_dict() for e in state.events if e.id > after]
        truncated = bool(state.events_truncated and after < state.truncated_before_id)
        payload: dict[str, Any] = {"events": events}
        if truncated:
            payload["truncated"] = True
            payload["truncated_before_id"] = state.truncated_before_id
        return payload

    def set_model(self, model: str) -> dict[str, Any]:
        model = model.strip()
        if not model:
            raise ValueError("model 不能为空")
        if len(model) > MAX_MODEL_LEN:
            raise ValueError(f"model 过长（最多 {MAX_MODEL_LEN} 字符）")
        self.settings.model = model
        with self._lock:
            for state in self.threads.values():
                with state.lock:
                    if state.agent is not None:
                        state.saved_messages = list(state.agent.messages)
                    state.agent = None
        self._persist_threads()
        return self.status()

    def desktop_bootstrap(self) -> dict[str, Any]:
        token = self.pairing.ensure_desktop_token()
        self.pairing._save()
        return {
            "brand": "灵枢",
            "token": token,
            "mode": "desktop",
            "workdir": str(self.settings.workdir),
            "model": self.settings.model,
            "mock": self.mock,
        }

    def workspace_diff(self) -> dict[str, Any]:
        """电脑端/手机端共用：工作区按文件的改动 diff（含未跟踪）。"""
        return collect_workspace_diff(self.settings.workdir)

    def post_message(self, tid: str, text: str) -> dict[str, Any]:
        text = (text or "").strip()
        if not text:
            raise ValueError("消息不能为空")
        if not self.mock and not self.settings.has_api_key:
            raise ValueError("电脑端尚未配置 API Key")
        state = self._get(tid)
        if state is None:
            raise KeyError(tid)
        with state.lock:
            if state.status in {"running", "waiting_approval"}:
                raise RuntimeError("该会话正在执行任务，请稍候")
            state.cancel.clear()
            state.status = "running"
            if state.title in {"新会话", ""}:
                state.title = text[:40]
        self._persist_threads()
        worker = threading.Thread(target=self._run_ask, args=(state, text), daemon=True)
        worker.start()
        return self._thread_summary(state)

    def interrupt_thread(self, tid: str) -> dict[str, Any]:
        """中断正在运行（或等待审批）的任务；会话回到空闲，可继续发指令。"""
        state = self._get(tid)
        if state is None:
            raise KeyError(tid)
        with state.lock:
            if state.status not in {"running", "waiting_approval"}:
                raise RuntimeError("当前没有正在运行的任务")
            state.cancel.set()
        # 若卡在审批上：按拒绝处理，让 confirm 返回，随后 Agent 检查 cancel
        with self._lock:
            pending = [
                a for a in self.approvals.values() if a.thread_id == tid and not a.event.is_set()
            ]
        for approval in pending:
            approval.allowed = False
            approval.event.set()
        return self._thread_summary(state)

    def resolve_approval(self, approval_id: str, allow: bool) -> dict[str, Any]:
        with self._lock:
            pending = self.approvals.get(approval_id)
        if pending is None:
            raise KeyError(approval_id)
        pending.allowed = bool(allow)
        pending.event.set()
        return {"id": pending.id, "allowed": pending.allowed}

    def _run_ask(self, state: ThreadState, text: str) -> None:
        try:
            agent = self._agent_for(state)
            agent.ask(text)
            with state.lock:
                state.status = "idle"
                state.cancel.clear()
                if state.agent is not None:
                    state.saved_messages = list(state.agent.messages)
            self._push(state, "done", {"ok": True})
        except AgentInterrupted:
            with state.lock:
                state.status = "idle"
                state.cancel.clear()
                if state.agent is not None:
                    state.saved_messages = list(state.agent.messages)
            self._push(state, "interrupted", {"ok": True, "message": "任务已中断"})
        except LLMError as exc:
            with state.lock:
                state.status = "error"
                state.cancel.clear()
            self._push(state, "error", {"message": str(exc)})
        except Exception as exc:
            with state.lock:
                state.status = "error"
                state.cancel.clear()
            self._push(state, "error", {"message": redact_text(str(exc))})

    def _agent_for(self, state: ThreadState) -> Agent:
        if state.agent is None:
            llm: LLMClient = scripted_write_hello() if self.mock else OpenAICompatClient(self.settings)

            def confirm(reason: str) -> bool:
                return self._confirm(state, reason)

            def on_event(kind: str, payload: dict[str, Any]) -> None:
                self._push(state, kind, payload)

            def should_cancel() -> bool:
                return state.cancel.is_set()

            state.agent = Agent(
                self.settings,
                llm,
                confirm=confirm,
                auto_approve=False,
                on_event=on_event,
                should_cancel=should_cancel,
            )
            # 切换工作目录/模型或重启后：还原历史消息，并刷新 system 中的 workdir
            if state.saved_messages:
                restored = list(state.saved_messages)
                if restored and restored[0].get("role") == "system":
                    restored[0] = {
                        "role": "system",
                        "content": SYSTEM_PROMPT.format(workdir=str(self.settings.workdir)),
                    }
                    state.agent.messages = restored
                else:
                    state.agent.messages.extend(restored)
                state.saved_messages = None
            else:
                # 无快照时从事件粗略重建对话（重启恢复）
                rebuilt = self._messages_from_events(state)
                if rebuilt:
                    state.agent.messages = rebuilt
        else:
            # 复用已有 Agent 时仍绑定当前会话的中断标志
            state.agent.should_cancel = lambda: state.cancel.is_set()
        return state.agent

    def _messages_from_events(self, state: ThreadState) -> list[dict[str, Any]] | None:
        msgs: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT.format(workdir=str(self.settings.workdir))}
        ]
        found = False
        with state.lock:
            events = list(state.events)
        for ev in events:
            if ev.kind == "user":
                text = str((ev.payload or {}).get("text") or "")
                if text:
                    msgs.append({"role": "user", "content": text})
                    found = True
            elif ev.kind == "assistant":
                text = str((ev.payload or {}).get("text") or "")
                if text:
                    msgs.append({"role": "assistant", "content": text})
                    found = True
        return msgs if found else None

    def _confirm(self, state: ThreadState, reason: str) -> bool:
        if state.cancel.is_set():
            return False
        pending = PendingApproval(id=uuid.uuid4().hex[:10], thread_id=state.id, reason=reason)
        with self._lock:
            self.approvals[pending.id] = pending
        with state.lock:
            state.status = "waiting_approval"
        self._persist_threads()
        self._push(state, "approval", {"id": pending.id, "reason": reason})
        # 分段等待，便于中断时尽快返回
        deadline = time.time() + 300
        while time.time() < deadline:
            if state.cancel.is_set():
                pending.allowed = False
                pending.event.set()
                break
            if pending.event.wait(timeout=0.5):
                break
        with self._lock:
            self.approvals.pop(pending.id, None)
        with state.lock:
            if state.cancel.is_set():
                # 中断路径由 _run_ask 置 idle；此处保持 running 直到 Agent 抛出
                state.status = "running"
            else:
                state.status = "running"
        allowed = bool(pending.event.is_set() and pending.allowed and not state.cancel.is_set())
        self._push(state, "approval_resolved", {"id": pending.id, "allowed": allowed})
        return allowed

    def _push(self, state: ThreadState, kind: str, payload: dict[str, Any]) -> None:
        with state.lock:
            state.seq += 1
            event = HubEvent(id=state.seq, kind=kind, payload=payload)
            state.events.append(event)
            if len(state.events) > 500:
                dropped = state.events[:-400]
                state.events = state.events[-400:]
                state.events_truncated = True
                state.truncated_before_id = max(state.truncated_before_id, dropped[-1].id if dropped else 0)
            waiters = list(state.waiters)
            state.waiters.clear()
        for waiter in waiters:
            waiter.set()
        self._persist_threads()

    def _get(self, tid: str) -> ThreadState | None:
        with self._lock:
            return self.threads.get(tid)

    def _persist_threads(self) -> None:
        with self._lock:
            items = list(self.threads.values())
        serializable = []
        for state in items:
            with state.lock:
                # 文件保存真实状态；加载（重启）时再把未完成的 running/waiting_approval 转成 error
                serializable.append(
                    {
                        "id": state.id,
                        "title": state.title,
                        "created_at": state.created_at,
                        "status": state.status,
                        "seq": state.seq,
                        "events_truncated": state.events_truncated,
                        "truncated_before_id": state.truncated_before_id,
                        "events": [e.as_dict() for e in state.events],
                        "saved_messages": state.saved_messages
                        or (list(state.agent.messages) if state.agent is not None else None),
                    }
                )
        try:
            _atomic_write_json(self.threads_path, {"threads": serializable})
        except OSError:
            pass

    def _load_threads(self) -> None:
        path = self.threads_path
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        raw = data.get("threads") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            return
        loaded: dict[str, ThreadState] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            tid = str(item.get("id") or "").strip()
            if not tid:
                continue
            events: list[HubEvent] = []
            for ev in item.get("events") or []:
                if not isinstance(ev, dict):
                    continue
                try:
                    events.append(
                        HubEvent(
                            id=int(ev.get("id") or 0),
                            kind=str(ev.get("kind") or ""),
                            payload=ev.get("payload") if isinstance(ev.get("payload"), dict) else {},
                            ts=float(ev.get("ts") or time.time()),
                        )
                    )
                except (TypeError, ValueError):
                    continue
            status = str(item.get("status") or "idle")
            if status in {"running", "waiting_approval"}:
                status = "error"
            saved = item.get("saved_messages")
            if saved is not None and not isinstance(saved, list):
                saved = None
            state = ThreadState(
                id=tid,
                title=str(item.get("title") or "会话"),
                created_at=float(item.get("created_at") or time.time()),
                status=status,
                events=events,
                seq=int(item.get("seq") or (events[-1].id if events else 0)),
                events_truncated=bool(item.get("events_truncated")),
                truncated_before_id=int(item.get("truncated_before_id") or 0),
                saved_messages=saved,
            )
            loaded[tid] = state
        with self._lock:
            self.threads = loaded

    @staticmethod
    def _thread_summary(state: ThreadState) -> dict[str, Any]:
        return {
            "id": state.id,
            "title": state.title,
            "status": state.status,
            "created_at": state.created_at,
            "event_count": state.seq,
        }

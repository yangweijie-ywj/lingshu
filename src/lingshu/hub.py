"""电脑端会话中枢：线程、审批、事件流。手机 App 通过 serve 访问这里。"""

from __future__ import annotations

import secrets
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from lingshu.agent import Agent
from lingshu.config import Settings
from lingshu.llm import LLMClient, LLMError, OpenAICompatClient, scripted_write_hello
from lingshu.pairing import PairingStore
from lingshu.redact import redact_text


PAIR_FREE_ATTEMPTS = 5
PAIR_MAX_BACKOFF = 300.0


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
    lock: threading.Lock = field(default_factory=threading.Lock)
    waiters: list[threading.Event] = field(default_factory=list)


class LingshuHub:
    def __init__(
        self,
        settings: Settings,
        *,
        mock: bool = False,
        token: str | None = None,
        pairing: PairingStore | None = None,
    ) -> None:
        self.settings = settings
        self.mock = mock
        self.pairing = pairing or PairingStore()
        self._extra_tokens = [token] if token else []
        self.threads: dict[str, ThreadState] = {}
        self.approvals: dict[str, PendingApproval] = {}
        self._lock = threading.Lock()
        # 配对失败锁定按来源（如客户端 IP），避免一人输错锁死所有人
        self._pair_failures: dict[str, int] = {}
        self._pair_locked_until: dict[str, float] = {}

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

    def connection_info(self, *, port: int) -> dict[str, Any]:
        from lingshu.connection import connection_payload

        host = local_ipv4()
        return connection_payload(
            host=host,
            port=port,
            invite=self.invite,
            workdir=str(self.settings.workdir),
            model=self.settings.model,
            device_count=len(self.pairing.devices),
            phone_enabled=True,
        )

    def set_workdir(self, workdir: str) -> dict[str, Any]:
        from pathlib import Path

        path = Path(workdir).expanduser().resolve()
        if not path.is_dir():
            raise ValueError(f"工作目录不存在：{path}")
        self.settings.workdir = path
        # 已有会话里的 Agent 绑定旧目录；清空以便下次用新目录重建
        with self._lock:
            for state in self.threads.values():
                with state.lock:
                    state.agent = None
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
        return self._thread_summary(state)

    def get_thread(self, tid: str) -> dict[str, Any] | None:
        state = self._get(tid)
        if state is None:
            return None
        with state.lock:
            events = [e.as_dict() for e in state.events]
            summary = self._thread_summary(state)
        summary["events"] = events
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
        self.settings.model = model
        with self._lock:
            for state in self.threads.values():
                with state.lock:
                    state.agent = None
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
            state.status = "running"
            if state.title in {"新会话", ""}:
                state.title = text[:40]
        worker = threading.Thread(target=self._run_ask, args=(state, text), daemon=True)
        worker.start()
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
            self._push(state, "done", {"ok": True})
        except LLMError as exc:
            with state.lock:
                state.status = "error"
            self._push(state, "error", {"message": str(exc)})
        except Exception as exc:
            with state.lock:
                state.status = "error"
            self._push(state, "error", {"message": redact_text(str(exc))})

    def _agent_for(self, state: ThreadState) -> Agent:
        if state.agent is None:
            llm: LLMClient = scripted_write_hello() if self.mock else OpenAICompatClient(self.settings)

            def confirm(reason: str) -> bool:
                return self._confirm(state, reason)

            def on_event(kind: str, payload: dict[str, Any]) -> None:
                self._push(state, kind, payload)

            state.agent = Agent(
                self.settings,
                llm,
                confirm=confirm,
                auto_approve=False,
                on_event=on_event,
            )
        return state.agent

    def _confirm(self, state: ThreadState, reason: str) -> bool:
        pending = PendingApproval(id=uuid.uuid4().hex[:10], thread_id=state.id, reason=reason)
        with self._lock:
            self.approvals[pending.id] = pending
        with state.lock:
            state.status = "waiting_approval"
        self._push(state, "approval", {"id": pending.id, "reason": reason})
        ok = pending.event.wait(timeout=300)
        with self._lock:
            self.approvals.pop(pending.id, None)
        with state.lock:
            state.status = "running"
        allowed = bool(ok and pending.allowed)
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

    def _get(self, tid: str) -> ThreadState | None:
        with self._lock:
            return self.threads.get(tid)

    @staticmethod
    def _thread_summary(state: ThreadState) -> dict[str, Any]:
        return {
            "id": state.id,
            "title": state.title,
            "status": state.status,
            "created_at": state.created_at,
            "event_count": state.seq,
        }

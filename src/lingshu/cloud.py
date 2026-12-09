"""云端服务：账号、用户自配模型接口、任务执行。"""

from __future__ import annotations

import base64
import html
import json
import os
import re
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from lingshu.accounts import AccountError, AccountStore, LoginLockedError, User
from lingshu.agent import Agent
from lingshu.config import Settings
from lingshu.github import (
    GitHubApp,
    GitHubError,
    StateStore,
    authorize_url,
    create_pull_request,
    exchange_code,
    list_repos,
)
from lingshu.llm import LLMError, OpenAICompatClient, scripted_write_hello
from lingshu.redact import redact_text
from lingshu.sandbox import DockerRunner

MAX_PROMPT = 20_000
MAX_CONCURRENT_PER_USER = 2


class RegisterIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class ModelConfigIn(BaseModel):
    api_key: str | None = Field(default=None, max_length=512)
    base_url: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=100)


class TaskIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT)
    repo: str = Field(default="", max_length=200, description="GitHub 仓库全名，如 owner/name；留空则只改用户目录")
    base_branch: str = Field(default="", max_length=100)
    create_pr: bool = True


@dataclass
class TaskState:
    id: str
    user_id: str
    prompt: str
    status: str = "queued"
    repo: str = ""
    branch: str = ""
    pr_url: str = ""
    base_branch: str = ""
    create_pr: bool = True
    created_at: float = field(default_factory=time.time)
    events: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)


_REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}$")


def _valid_repo(repo: str) -> bool:
    if not _REPO_RE.match(repo) or ".." in repo:
        return False
    return not repo.split("/", 1)[1].startswith(".")


def _git_env(token: str) -> dict[str, str]:
    """让 git 通过 HTTPS 使用 token，且不把 token 写进 URL 或磁盘配置。

    空 token 时不加认证头，避免发出无效 Basic 头。
    """
    env: dict[str, str] = {
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_KEY_0": "credential.helper",
        "GIT_CONFIG_VALUE_0": "",
    }
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env.update(
            {
                "GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": "http.extraheader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
                "GIT_CONFIG_KEY_1": "credential.helper",
                "GIT_CONFIG_VALUE_1": "",
            }
        )
    else:
        env["GIT_CONFIG_COUNT"] = "1"
    return env


def _git(argv: list[str], cwd: Path, env: dict[str, str] | None = None, timeout: float = 180.0) -> str:
    completed = subprocess.run(
        ["git", "-c", "user.name=lingshu", "-c", "user.email=lingshu@users.noreply.github.com", *argv],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**os.environ, **(env or {})},
    )
    out = ((completed.stdout or "") + (completed.stderr or "")).strip()
    if completed.returncode != 0:
        raise RuntimeError(f"git {' '.join(argv[:2])} 失败: {out[-500:]}")
    return out


class TaskRunner:
    """每个用户独立工作目录，用该用户自己的模型接口跑任务。"""

    def __init__(
        self,
        accounts: AccountStore,
        *,
        root: Path,
        mock: bool = False,
        sandbox: bool = True,
        persist_path: Path | None = None,
    ) -> None:
        self.accounts = accounts
        self.root = root
        self.mock = mock
        self.sandbox = sandbox and not mock
        self._lock = threading.Lock()
        self._tasks: dict[str, TaskState] = {}
        self._active: dict[str, int] = {}
        self.persist_path = persist_path or (root.parent / "tasks.json")
        self._load_tasks()

    def _user_dir(self, user_id: str) -> Path:
        d = self.root / user_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def create(self, user_id: str, prompt: str, *, repo: str = "", base_branch: str = "", create_pr: bool = True) -> TaskState:
        prompt = prompt.strip()
        if not prompt:
            raise ValueError("任务内容不能为空")
        cfg = self.accounts.api_key_for(user_id)
        if not self.mock and cfg is None:
            raise ValueError("请先在设置中配置模型接口的 API Key")
        repo = repo.strip()
        if repo and not _valid_repo(repo):
            raise ValueError("仓库名格式应为 owner/name")
        if repo and not self.mock and self.accounts.github(user_id) is None:
            raise ValueError("请先在设置中授权 GitHub")
        with self._lock:
            if self._active.get(user_id, 0) >= MAX_CONCURRENT_PER_USER:
                raise RuntimeError("同时运行的任务过多，请稍后再试")
            self._active[user_id] = self._active.get(user_id, 0) + 1
        task = TaskState(
            id=uuid.uuid4().hex[:12],
            user_id=user_id,
            prompt=prompt,
            status="running",
            repo=repo,
            branch=f"lingshu/{uuid.uuid4().hex[:12]}" if repo else "",
            base_branch=base_branch.strip(),
            create_pr=create_pr,
        )
        with self._lock:
            self._tasks[task.id] = task
        self._persist_tasks()
        threading.Thread(target=self._run, args=(task,), daemon=True).start()
        return task

    def get(self, user_id: str, task_id: str) -> TaskState | None:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None or task.user_id != user_id:
            return None
        return task

    def list_for(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            tasks = [t for t in self._tasks.values() if t.user_id == user_id]
        return [self._summary(t) for t in sorted(tasks, key=lambda t: t.created_at, reverse=True)]

    def _summary(self, task: TaskState) -> dict[str, Any]:
        return {
            "id": task.id,
            "prompt": task.prompt[:80],
            "status": task.status,
            "repo": task.repo,
            "branch": task.branch,
            "pr_url": task.pr_url,
            "created_at": task.created_at,
        }

    def _push(self, task: TaskState, kind: str, payload: dict[str, Any]) -> None:
        with task.lock:
            task.events.append({"id": len(task.events) + 1, "kind": kind, "payload": payload, "ts": time.time()})
        self._persist_tasks()

    def _persist_tasks(self) -> None:
        with self._lock:
            items = list(self._tasks.values())
        serializable = []
        for task in items:
            with task.lock:
                # 文件保存真实状态；加载时再把未完成的 running/queued 转成 error
                serializable.append(
                    {
                        "id": task.id,
                        "user_id": task.user_id,
                        "prompt": task.prompt,
                        "status": task.status,
                        "repo": task.repo,
                        "branch": task.branch,
                        "pr_url": task.pr_url,
                        "base_branch": task.base_branch,
                        "create_pr": task.create_pr,
                        "created_at": task.created_at,
                        "events": list(task.events),
                    }
                )
        try:
            path = self.persist_path
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps({"tasks": serializable}, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                tmp.chmod(0o600)
            except OSError:
                pass
            tmp.replace(path)
            try:
                path.chmod(0o600)
            except OSError:
                pass
        except OSError:
            pass

    def _load_tasks(self) -> None:
        path = self.persist_path
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        raw = data.get("tasks") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            return
        loaded: dict[str, TaskState] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            tid = str(item.get("id") or "").strip()
            uid = str(item.get("user_id") or "").strip()
            if not tid or not uid:
                continue
            status = str(item.get("status") or "error")
            if status in {"running", "queued"}:
                status = "error"
            events = item.get("events") if isinstance(item.get("events"), list) else []
            loaded[tid] = TaskState(
                id=tid,
                user_id=uid,
                prompt=str(item.get("prompt") or ""),
                status=status,
                repo=str(item.get("repo") or ""),
                branch=str(item.get("branch") or ""),
                pr_url=str(item.get("pr_url") or ""),
                base_branch=str(item.get("base_branch") or ""),
                create_pr=bool(item.get("create_pr", True)),
                created_at=float(item.get("created_at") or time.time()),
                events=list(events),
            )
        with self._lock:
            self._tasks = loaded

    def _run(self, task: TaskState) -> None:
        try:
            if task.repo:
                workdir = self._prepare_repo(task)
            else:
                workdir = self._user_dir(task.user_id)
            if self.mock:
                llm = scripted_write_hello()
                settings = Settings(workdir=workdir)
            else:
                cfg = self.accounts.api_key_for(task.user_id)
                if cfg is None:
                    raise ValueError("未配置 API Key")
                key, base_url, model = cfg
                llm = OpenAICompatClient(Settings(workdir=workdir, api_key=key, base_url=base_url, model=model))
                settings = llm.settings
            # 有 Docker 沙箱时可自动放行「需确认」命令（破坏范围在容器内）；
            # --no-sandbox 时不自动放行，无交互确认回调则拒绝执行。
            agent = Agent(
                settings,
                llm,
                auto_approve=bool(self.sandbox),
                runner=DockerRunner() if self.sandbox else None,
                on_event=lambda kind, payload: self._push(task, kind, payload),
            )
            result = agent.ask(task.prompt)
            if task.repo:
                self._finish_repo(task, workdir, result.text)
            self._push(task, "done", {"ok": True, "text": result.text[:4000]})
            task.status = "done"
        except (LLMError, GitHubError, RuntimeError, ValueError) as exc:
            self._push(task, "error", {"message": redact_text(str(exc))})
            task.status = "error"
        except Exception as exc:
            self._push(task, "error", {"message": redact_text(str(exc))})
            task.status = "error"
        finally:
            with self._lock:
                self._active[task.user_id] = max(0, self._active.get(task.user_id, 0) - 1)
            self._persist_tasks()

    def _prepare_repo(self, task: TaskState) -> Path:
        """克隆到该任务的专属目录并切出任务分支。目录名只用服务端生成的 ID。"""
        workdir = self.root / task.user_id / "repos" / task.id
        workdir.parent.mkdir(parents=True, exist_ok=True)
        if self.mock:
            # mock：不访问 GitHub，本地建空仓库即可
            self._push(task, "git", {"step": "clone", "repo": task.repo, "mock": True})
            workdir.mkdir(parents=True, exist_ok=True)
            if not (workdir / ".git").exists():
                _git(["init", "-q"], workdir)
                (workdir / "README.md").write_text(f"# {task.repo}\n", encoding="utf-8")
                _git(["add", "README.md"], workdir)
                _git(["commit", "-q", "-m", "mock init"], workdir)
            branch = task.branch
            _git(["checkout", "-q", "-b", branch], workdir)
            return workdir

        link = self.accounts.github(task.user_id)
        if link is None:
            raise ValueError("请先在设置中授权 GitHub")
        token = link["token"]
        url = f"https://github.com/{task.repo}.git"
        self._push(task, "git", {"step": "clone", "repo": task.repo})
        _git(["clone", "--depth", "1", url, str(workdir)], workdir.parent, env=_git_env(token))
        base = task.base_branch
        if base:
            _git(["fetch", "--depth", "1", "origin", base], workdir, env=_git_env(token))
            _git(["checkout", "-q", "FETCH_HEAD"], workdir, env=_git_env(token))
        branch = task.branch
        _git(["checkout", "-q", "-b", branch], workdir, env=_git_env(token))
        return workdir

    def _finish_repo(self, task: TaskState, workdir: Path, summary: str) -> None:
        link = self.accounts.github(task.user_id)
        if link is None and not self.mock:
            raise ValueError("请先在设置中授权 GitHub")
        token = link["token"] if link else ""
        env = _git_env(token)
        if not _git(["status", "--porcelain"], workdir, env=env):
            self._push(task, "git", {"step": "noop", "message": "没有文件改动，无需提交"})
            return
        title = task.prompt.strip().splitlines()[0][:72] or "灵枢任务"
        _git(["add", "-A"], workdir, env=env)
        _git(["commit", "-q", "-m", f"lingshu: {title}"], workdir, env=env)
        if self.mock:
            self._push(task, "git", {"step": "commit", "message": "mock 模式：已本地提交，不推送"})
            return
        base = task.base_branch
        if not base:
            base = _git(["rev-parse", "--abbrev-ref", "origin/HEAD"], workdir, env=env).strip() or "main"
        self._push(task, "git", {"step": "push", "branch": task.branch})
        _git(["push", "-u", "origin", task.branch], workdir, env=env)
        if task.create_pr:
            pr = create_pull_request(
                token,
                task.repo,
                branch=task.branch,
                base=base,
                title=f"lingshu: {title}",
                body=f"{summary[:4000]}\n\n---\n由灵枢自动创建",
            )
            task.pr_url = str(pr.get("html_url") or "")
            self._push(task, "git", {"step": "pr", "url": task.pr_url})


def _bearer(authorization: str) -> str:
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return ""


def create_app(
    accounts: AccountStore,
    *,
    root: Path,
    mock: bool = False,
    sandbox: bool = True,
) -> FastAPI:
    app = FastAPI(title="灵枢云端", version="0.4.0")

    @app.exception_handler(AccountError)
    async def _account_error(request: Request, exc: AccountError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(LoginLockedError)
    async def _locked(request: Request, exc: LoginLockedError) -> JSONResponse:
        return JSONResponse(status_code=429, content={"detail": str(exc)})

    def current_user(authorization: str = Header(default="")) -> User:
        user = accounts.verify_token(_bearer(authorization))
        if user is None:
            raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
        return user

    runner = TaskRunner(accounts, root=root, mock=mock, sandbox=sandbox)

    @app.post("/api/auth/register")
    async def register(body: RegisterIn) -> dict[str, Any]:
        user = accounts.register(body.email, body.password)
        return {"token": accounts.issue_token(user.id), "user": user.as_dict()}

    def _client_source(request: Request) -> str:
        # 默认不信任 X-Forwarded-For（可被客户端伪造绕过登录锁定）。
        # 仅当显式配置 LINGSHU_TRUST_PROXY=1 时才采用该头。
        if os.environ.get("LINGSHU_TRUST_PROXY", "").strip() == "1":
            forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
            if forwarded:
                return forwarded
        if request.client and request.client.host:
            return request.client.host
        return "unknown"

    async def _login(body: LoginIn, request: Request) -> dict[str, Any]:
        user = accounts.login(body.email, body.password, source=_client_source(request))
        return {"token": accounts.issue_token(user.id), "user": user.as_dict()}

    @app.post("/api/auth/login")
    async def login(body: LoginIn, request: Request) -> dict[str, Any]:
        return await _login(body, request)

    @app.get("/api/me")
    async def me(user: User = Depends(current_user)) -> dict[str, Any]:
        return user.as_dict()

    @app.get("/api/model-config")
    async def get_config(user: User = Depends(current_user)) -> dict[str, Any]:
        return accounts.get_model_config(user.id).as_dict()

    @app.put("/api/model-config")
    async def set_config(body: ModelConfigIn, user: User = Depends(current_user)) -> dict[str, Any]:
        # 部分更新：仅传入的字段生效；省略的字段保留原值
        kwargs: dict[str, Any] = {}
        if body.api_key is not None:
            if not body.api_key.strip():
                raise HTTPException(status_code=400, detail="API Key 不能为空")
            kwargs["api_key"] = body.api_key
        if body.base_url is not None:
            kwargs["base_url"] = body.base_url
        if body.model is not None:
            kwargs["model"] = body.model
        return accounts.set_model_config(user.id, **kwargs).as_dict()

    @app.post("/api/tasks")
    async def create_task(body: TaskIn, user: User = Depends(current_user)) -> dict[str, Any]:
        try:
            task = runner.create(
                user.id,
                body.prompt,
                repo=body.repo,
                base_branch=body.base_branch,
                create_pr=body.create_pr,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=429, detail=str(exc))
        return runner._summary(task)

    @app.get("/api/tasks")
    async def list_tasks(user: User = Depends(current_user)) -> dict[str, Any]:
        return {"tasks": runner.list_for(user.id)}

    @app.get("/api/tasks/{task_id}")
    async def get_task(task_id: str, user: User = Depends(current_user)) -> dict[str, Any]:
        task = runner.get(user.id, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        with task.lock:
            events = list(task.events)
        return {**runner._summary(task), "prompt": task.prompt, "events": events}

    github_app = _github_app_from_env()
    states = StateStore()

    @app.get("/api/github/status")
    async def github_status(user: User = Depends(current_user)) -> dict[str, Any]:
        return accounts.github_status(user.id)

    @app.post("/api/github/unlink")
    async def github_unlink(user: User = Depends(current_user)) -> dict[str, Any]:
        accounts.unlink_github(user.id)
        return {"linked": False}

    @app.get("/api/github/login")
    async def github_login(user: User = Depends(current_user)) -> dict[str, Any]:
        if github_app is None:
            raise HTTPException(status_code=503, detail="服务器未配置 GitHub OAuth")
        return {"url": authorize_url(github_app, states.issue(user.id))}

    @app.get("/api/github/callback")
    async def github_callback(code: str = "", state: str = "", error: str = "") -> Any:
        user_id = states.consume(state)
        if error or not code or user_id is None:
            return HTMLResponse(
                "<!doctype html><meta charset=utf-8><title>GitHub 授权失败</title>"
                "<h1>GitHub 授权失败</h1><p>请关闭本页，回到灵枢设置重试。</p>",
                status_code=400,
            )
        try:
            token, login_name = exchange_code(github_app, code)
        except GitHubError as exc:
            safe = html.escape(str(exc), quote=True)
            return HTMLResponse(
                "<!doctype html><meta charset=utf-8><title>GitHub 授权失败</title>"
                f"<h1>GitHub 授权失败</h1><p>{safe}</p><p>请关闭本页重试。</p>",
                status_code=400,
            )
        accounts.link_github(user_id, token=token, login=login_name)
        safe_login = html.escape(str(login_name), quote=True)
        return HTMLResponse(
            "<!doctype html><meta charset=utf-8><title>GitHub 授权成功</title>"
            f"<h1>GitHub 授权成功</h1><p>已关联账号 {safe_login}。可以关闭本页。</p>"
        )

    @app.get("/api/github/repos")
    async def github_repos(user: User = Depends(current_user)) -> dict[str, Any]:
        link = accounts.github(user.id)
        if link is None:
            raise HTTPException(status_code=400, detail="请先授权 GitHub")
        try:
            return {"repos": list_repos(link["token"])}
        except GitHubError as exc:
            raise HTTPException(status_code=502, detail=str(exc))

    return app


def _github_app_from_env() -> GitHubApp | None:
    client_id = os.environ.get("LINGSHU_GITHUB_CLIENT_ID") or ""
    client_secret = os.environ.get("LINGSHU_GITHUB_CLIENT_SECRET") or ""
    redirect_uri = os.environ.get("LINGSHU_GITHUB_REDIRECT_URI") or ""
    if not (client_id and client_secret and redirect_uri):
        return None
    return GitHubApp(client_id=client_id, client_secret=client_secret, redirect_uri=redirect_uri)

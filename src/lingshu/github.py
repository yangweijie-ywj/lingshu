"""GitHub OAuth 授权与仓库访问。"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

GITHUB_AUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_API = "https://api.github.com"
STATE_TTL = 600.0


class GitHubError(RuntimeError):
    pass


@dataclass
class GitHubApp:
    client_id: str
    client_secret: str
    redirect_uri: str


class StateStore:
    """OAuth state → user_id，一次性、10 分钟过期，防 CSRF。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, tuple[str, float]] = {}

    def issue(self, user_id: str) -> str:
        state = secrets.token_urlsafe(24)
        with self._lock:
            now = time.time()
            for k, (_, exp) in list(self._data.items()):
                if exp < now:
                    self._data.pop(k, None)
            self._data[state] = (user_id, now + STATE_TTL)
        return state

    def consume(self, state: str) -> str | None:
        with self._lock:
            item = self._data.pop(state, None)
        if item is None:
            return None
        user_id, exp = item
        return user_id if time.time() < exp else None


def authorize_url(app: GitHubApp, state: str) -> str:
    query = urlencode(
        {
            "client_id": app.client_id,
            "redirect_uri": app.redirect_uri,
            "scope": "repo read:user",
            "state": state,
        }
    )
    return f"{GITHUB_AUTH_URL}?{query}"


def exchange_code(app: GitHubApp, code: str) -> tuple[str, str]:
    """用授权码换 token，返回 (token, github_login)。"""
    resp = httpx.post(
        GITHUB_TOKEN_URL,
        data={"client_id": app.client_id, "client_secret": app.client_secret, "code": code},
        headers={"Accept": "application/json"},
        timeout=20.0,
    )
    if resp.status_code != 200:
        raise GitHubError(f"GitHub 授权失败（HTTP {resp.status_code}）")
    body = resp.json()
    token = body.get("access_token")
    if not token:
        raise GitHubError("GitHub 未返回访问令牌")
    me = httpx.get(
        f"{GITHUB_API}/user",
        headers=_headers(token),
        timeout=20.0,
    )
    if me.status_code != 200:
        raise GitHubError("无法读取 GitHub 用户信息")
    return token, str(me.json().get("login") or "")


def list_repos(token: str, *, limit: int = 100) -> list[dict[str, Any]]:
    repos: list[dict[str, Any]] = []
    page = 1
    while len(repos) < limit:
        resp = httpx.get(
            f"{GITHUB_API}/user/repos",
            headers=_headers(token),
            params={"per_page": min(100, limit - len(repos)), "page": page, "sort": "updated", "type": "all"},
            timeout=20.0,
        )
        if resp.status_code != 200:
            raise GitHubError(f"读取仓库列表失败（HTTP {resp.status_code}）")
        batch = resp.json()
        if not batch:
            break
        for r in batch:
            repos.append(
                {
                    "full_name": r["full_name"],
                    "private": bool(r.get("private")),
                    "default_branch": r.get("default_branch") or "main",
                    "clone_url": r.get("clone_url") or "",
                    "pushed_at": r.get("pushed_at") or "",
                }
            )
        if len(batch) < 100:
            break
        page += 1
    return repos[:limit]


def create_branch(token: str, repo: str, branch: str, from_ref: str) -> None:
    ref = _api(token, "GET", f"/repos/{repo}/git/ref/heads/{from_ref}")
    sha = ref["object"]["sha"]
    _api(token, "POST", f"/repos/{repo}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": sha})


def delete_branch(token: str, repo: str, branch: str) -> None:
    _api(token, "DELETE", f"/repos/{repo}/git/refs/heads/{branch}")


def create_pull_request(token: str, repo: str, *, branch: str, base: str, title: str, body: str) -> dict[str, Any]:
    return _api(
        token,
        "POST",
        f"/repos/{repo}/pulls",
        json={"title": title, "head": branch, "base": base, "body": body},
    )


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _api(token: str, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
    resp = httpx.request(method, f"{GITHUB_API}{path}", headers=_headers(token), timeout=20.0, **kwargs)
    if resp.status_code >= 400:
        detail = resp.text[:300]
        raise GitHubError(f"GitHub API {method} {path} 失败（HTTP {resp.status_code}）: {detail}")
    if resp.status_code == 204 or not resp.content:
        return {}
    return resp.json()

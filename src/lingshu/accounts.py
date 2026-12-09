"""账号与用户模型配置：注册 / 登录 / JWT / 用户自配的模型接口。"""

from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from lingshu.config import DEFAULT_BASE_URL, DEFAULT_MODEL

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
JWT_TTL = 7 * 24 * 3600
LOGIN_FREE_ATTEMPTS = 5
LOGIN_BACKOFF = 60.0
# 按邮箱的宽松上限：防伪造来源绕过暴力破解，又远高于单来源阈值以免锁死正常用户
LOGIN_EMAIL_FREE_ATTEMPTS = 30
LOGIN_EMAIL_BACKOFF = 120.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS user_keys (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    api_key_enc BLOB NOT NULL,
    base_url TEXT NOT NULL,
    model TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS github_links (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    token_enc BLOB NOT NULL,
    github_login TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


class AccountError(ValueError):
    pass


class LoginLockedError(AccountError):
    """登录失败次数过多，暂时拒绝。"""


@dataclass
class User:
    id: str
    email: str

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "email": self.email}


@dataclass
class ModelConfig:
    base_url: str
    model: str
    has_key: bool
    masked_key: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "base_url": self.base_url,
            "model": self.model,
            "has_key": self.has_key,
            "masked_key": self.masked_key,
        }


def _mask(key: str) -> str:
    if len(key) <= 8:
        return "***"
    return f"{key[:4]}…{key[-4:]}"


def _validate_password(password: str) -> str:
    if len(password) < 8 or len(password) > 128:
        raise AccountError("密码长度需在 8 到 128 位之间")
    return password


def _validate_base_url(base_url: str) -> str:
    base_url = base_url.strip().rstrip("/")
    if not base_url:
        return DEFAULT_BASE_URL
    if not base_url.startswith(("https://", "http://")):
        raise AccountError("接口地址必须以 http:// 或 https:// 开头")
    if os.environ.get("LINGSHU_ALLOW_INSECURE_MODEL_URL") != "1":
        parsed = urlparse(base_url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https":
            raise AccountError("接口地址必须使用 https://（本机调试可设 LINGSHU_ALLOW_INSECURE_MODEL_URL=1）")
        if not host or host == "localhost" or host.endswith(".localhost") or _is_private_ip(host):
            raise AccountError("接口地址不能指向内网或本机")
    return base_url


def _is_private_ip(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified


class AccountStore:
    def __init__(self, db_path: Path, secret: bytes) -> None:
        if len(secret) < 32:
            raise ValueError("LINGSHU_SECRET_KEY 至少需要 32 字节")
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(db_path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(_SCHEMA)
        self._db.commit()
        try:
            os.chmod(db_path, 0o600)
        except OSError:
            pass
        self._lock = threading.RLock()
        self._hasher = PasswordHasher()
        self._aes = AESGCM(hashlib.sha256(secret).digest())
        self._jwt_key = hashlib.sha256(b"jwt:" + secret).hexdigest()
        # 登录锁定：主锁按「来源 + 邮箱」；另加按邮箱的宽松上限限制错密暴力破解。
        # 正确密码始终放行（不因攻击者刷失败而锁死持有正确密码的用户）。
        self._failures: dict[str, int] = {}
        self._locked_until: dict[str, float] = {}
        self._email_failures: dict[str, int] = {}
        self._email_locked_until: dict[str, float] = {}

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def register(self, email: str, password: str) -> User:
        email = (email or "").strip().lower()
        if not _EMAIL_RE.match(email) or len(email) > 254:
            raise AccountError("邮箱格式不正确")
        _validate_password(password)
        pw_hash = self._hasher.hash(password)
        user = User(id=secrets.token_hex(16), email=email)
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO users (id, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                    (user.id, user.email, pw_hash, time.time()),
                )
                self._db.commit()
            except sqlite3.IntegrityError as exc:
                raise AccountError("该邮箱已注册") from exc
        return user

    def login(self, email: str, password: str, *, source: str = "unknown") -> User:
        email = (email or "").strip().lower()
        src = (source or "unknown").strip() or "unknown"
        lock_key = f"{src}|{email}"
        with self._lock:
            row = self._db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row is not None:
            try:
                self._hasher.verify(row["password_hash"], password)
            except (VerificationError, InvalidHashError):
                pass
            else:
                with self._lock:
                    self._failures.pop(lock_key, None)
                    self._locked_until.pop(lock_key, None)
                    self._email_failures.pop(email, None)
                    self._email_locked_until.pop(email, None)
                return User(id=row["id"], email=row["email"])
        # 仅错误密码受锁定；正确密码已在上方放行
        with self._lock:
            now = time.time()
            until = self._locked_until.get(lock_key, 0.0)
            if now < until:
                raise LoginLockedError(f"登录失败次数过多，请 {int(until - now) + 1} 秒后再试")
            email_until = self._email_locked_until.get(email, 0.0)
            if now < email_until:
                raise LoginLockedError(f"登录失败次数过多，请 {int(email_until - now) + 1} 秒后再试")
            count = self._failures.get(lock_key, 0) + 1
            self._failures[lock_key] = count
            email_count = self._email_failures.get(email, 0) + 1
            self._email_failures[email] = email_count
            if count >= LOGIN_FREE_ATTEMPTS:
                backoff = LOGIN_BACKOFF * min(2 ** (count - LOGIN_FREE_ATTEMPTS), 16)
                self._locked_until[lock_key] = time.time() + backoff
                raise LoginLockedError(f"登录失败次数过多，请 {int(backoff)} 秒后再试")
            if email_count >= LOGIN_EMAIL_FREE_ATTEMPTS:
                backoff = LOGIN_EMAIL_BACKOFF * min(2 ** (email_count - LOGIN_EMAIL_FREE_ATTEMPTS), 8)
                self._email_locked_until[email] = time.time() + backoff
                raise LoginLockedError(f"登录失败次数过多，请 {int(backoff)} 秒后再试")
        raise AccountError("邮箱或密码错误")

    def issue_token(self, user_id: str) -> str:
        now = int(time.time())
        return jwt.encode({"sub": user_id, "iat": now, "exp": now + JWT_TTL}, self._jwt_key, algorithm="HS256")

    def verify_token(self, token: str) -> User | None:
        try:
            payload = jwt.decode(token, self._jwt_key, algorithms=["HS256"])
        except jwt.PyJWTError:
            return None
        sub = str(payload.get("sub") or "")
        with self._lock:
            row = self._db.execute("SELECT id, email FROM users WHERE id = ?", (sub,)).fetchone()
        if row is None:
            return None
        return User(id=row["id"], email=row["email"])

    def set_model_config(
        self,
        user_id: str,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ) -> ModelConfig:
        """部分更新模型配置：省略的字段保留原值。首次配置必须提供 api_key。"""
        existing = self._key_row(user_id)
        if api_key is None:
            if existing is None:
                raise AccountError("API Key 不能为空")
            key_value = self._decrypt(user_id, existing["api_key_enc"])
            update_key = False
        else:
            key_value = api_key.strip()
            if not key_value:
                raise AccountError("API Key 不能为空")
            if len(key_value) > 512:
                raise AccountError("API Key 过长")
            update_key = True

        if base_url is None:
            resolved_base = existing["base_url"] if existing is not None else DEFAULT_BASE_URL
        else:
            resolved_base = _validate_base_url(base_url)

        if model is None:
            resolved_model = existing["model"] if existing is not None else DEFAULT_MODEL
        else:
            resolved_model = (model or "").strip() or DEFAULT_MODEL

        if update_key:
            nonce = secrets.token_bytes(12)
            blob = nonce + self._aes.encrypt(nonce, key_value.encode("utf-8"), user_id.encode("utf-8"))
        else:
            blob = existing["api_key_enc"]

        with self._lock:
            self._db.execute(
                "INSERT INTO user_keys (user_id, api_key_enc, base_url, model, created_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET api_key_enc = excluded.api_key_enc, "
                "base_url = excluded.base_url, model = excluded.model, created_at = excluded.created_at",
                (user_id, blob, resolved_base, resolved_model, time.time()),
            )
            self._db.commit()
        return ModelConfig(
            base_url=resolved_base,
            model=resolved_model,
            has_key=True,
            masked_key=_mask(key_value),
        )

    def get_model_config(self, user_id: str) -> ModelConfig:
        row = self._key_row(user_id)
        if row is None:
            return ModelConfig(base_url=DEFAULT_BASE_URL, model=DEFAULT_MODEL, has_key=False)
        return ModelConfig(
            base_url=row["base_url"],
            model=row["model"],
            has_key=True,
            masked_key=_mask(self._decrypt(user_id, row["api_key_enc"])),
        )

    def api_key_for(self, user_id: str) -> tuple[str, str, str] | None:
        """返回 (api_key, base_url, model)；未配置返回 None。"""
        row = self._key_row(user_id)
        if row is None:
            return None
        return self._decrypt(user_id, row["api_key_enc"]), row["base_url"], row["model"]

    def _key_row(self, user_id: str):
        with self._lock:
            return self._db.execute("SELECT * FROM user_keys WHERE user_id = ?", (user_id,)).fetchone()

    def _decrypt(self, user_id: str, blob: bytes) -> str:
        nonce, ciphertext = blob[:12], blob[12:]
        return self._aes.decrypt(nonce, ciphertext, user_id.encode("utf-8")).decode("utf-8")

    def link_github(self, user_id: str, *, token: str, login: str) -> None:
        nonce = secrets.token_bytes(12)
        aad = b"github:" + user_id.encode("utf-8")
        blob = nonce + self._aes.encrypt(nonce, token.encode("utf-8"), aad)
        with self._lock:
            self._db.execute(
                "INSERT INTO github_links (user_id, token_enc, github_login, created_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET token_enc = excluded.token_enc, "
                "github_login = excluded.github_login, created_at = excluded.created_at",
                (user_id, blob, login, time.time()),
            )
            self._db.commit()

    def unlink_github(self, user_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM github_links WHERE user_id = ?", (user_id,))
            self._db.commit()

    def github(self, user_id: str) -> dict[str, Any] | None:
        """返回 {"login", "token"}；未授权返回 None。"""
        with self._lock:
            row = self._db.execute(
                "SELECT token_enc, github_login FROM github_links WHERE user_id = ?", (user_id,)
            ).fetchone()
        if row is None:
            return None
        blob = row["token_enc"]
        aad = b"github:" + user_id.encode("utf-8")
        token = self._aes.decrypt(blob[:12], blob[12:], aad).decode("utf-8")
        return {"login": row["github_login"], "token": token}

    def github_status(self, user_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute(
                "SELECT github_login FROM github_links WHERE user_id = ?", (user_id,)
            ).fetchone()
        if row is None:
            return {"linked": False, "login": ""}
        return {"linked": True, "login": row["github_login"]}

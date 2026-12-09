"""密钥脱敏：防止 API Key 和密码泄露到日志、会话记录、终端输出。"""

from __future__ import annotations

import re
from pathlib import Path

# 含用户名:密码 与 空用户名 :密码（如 redis://:pass@host）
_URL_PASSWORD = re.compile(r"([a-z][a-z0-9+.-]*://[^/\s:@]*:)([^@/\s]+)(@)", re.I)

_SECRET_PATTERNS = [
    re.compile(r"sk-[a-zA-Z0-9_\-]{20,}", re.I),
    # GitHub PAT（含 fine-grained github_pat_）
    re.compile(r"\bghp_[a-zA-Z0-9]{20,}\b"),
    re.compile(r"\bgho_[a-zA-Z0-9]{20,}\b"),
    re.compile(r"\bghu_[a-zA-Z0-9]{20,}\b"),
    re.compile(r"\bghs_[a-zA-Z0-9]{20,}\b"),
    re.compile(r"\bghr_[a-zA-Z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[a-zA-Z0-9_]{20,}\b"),
    re.compile(r"Bearer\s+[a-zA-Z0-9_\-\.]{20,}", re.I),
    # AWS 密钥
    re.compile(r"(AWS_SECRET_ACCESS_KEY|aws_secret_access_key)\s*[=:]\s*\S+", re.I),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(api[_\-]?key|password|token|secret)[\"'\s:=]+([a-zA-Z0-9_\-\.]{8,})", re.I),
    re.compile(r"-----BEGIN (RSA|OPENSSH|PRIVATE) KEY-----[\s\S]+?-----END", re.I),
]

# 仅对明确的密钥文件名整体脱敏；.env.example 等示例文件不做整体脱敏
_SENSITIVE_BASENAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "credentials",
    "credentials.json",
    "secrets",
    "secrets.json",
    "secret",
    "id_rsa",
    "id_ed25519",
    "id_dsa",
    "id_ecdsa",
}
_SENSITIVE_SUFFIXES = (
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".jks",
)
_SENSITIVE_NAME_RE = re.compile(
    r"(^|\.)(env|secret|secrets|credential|credentials|password|passwd|token)(\.|$)",
    re.I,
)
# 示例/模板文件：只做文本模式脱敏，不整体打码
_EXAMPLE_NAME_RE = re.compile(r"\.(example|sample|template|dist)$", re.I)


def redact_text(text: str) -> str:
    """将可能的密钥打码为 ***。"""
    result = _URL_PASSWORD.sub(r"\1***\3", text)
    for pattern in _SECRET_PATTERNS:
        result = pattern.sub("***", result)
    return result


def _is_sensitive_path(path: str) -> bool:
    name = Path(path).name.lower()
    if not name:
        return False
    if _EXAMPLE_NAME_RE.search(name):
        return False
    if name in _SENSITIVE_BASENAMES:
        return True
    if name.endswith(_SENSITIVE_SUFFIXES):
        return True
    if _SENSITIVE_NAME_RE.search(name):
        return True
    return False


def redact_tool_output(path: str, output: str) -> str:
    """若工具操作的是明显的密钥文件，整个输出打码；否则只对文本做模式脱敏。"""
    if _is_sensitive_path(path):
        return '{"ok": true, "content": "[已脱敏]"}'
    return redact_text(output)

"""密钥脱敏：防止 API Key 和密码泄露到日志、会话记录、终端输出。"""

from __future__ import annotations

import re

_SECRET_PATTERNS = [
    re.compile(r"sk-[a-zA-Z0-9_\-]{20,}", re.I),
    re.compile(r"Bearer\s+[a-zA-Z0-9_\-\.]{20,}", re.I),
    re.compile(r"(api[_\-]?key|password|token|secret)[\"'\s:=]+([a-zA-Z0-9_\-\.]{8,})", re.I),
    re.compile(r"-----BEGIN (RSA|OPENSSH|PRIVATE) KEY-----[\s\S]+?-----END", re.I),
]


def redact_text(text: str) -> str:
    """将可能的密钥打码为 ***。"""
    result = text
    for pattern in _SECRET_PATTERNS:
        result = pattern.sub("***", result)
    return result


def redact_tool_output(path: str, output: str) -> str:
    """若工具操作的是明显的密钥文件，整个输出打码。"""
    lower = path.lower()
    if any(x in lower for x in [".env", "secret", "key", "token", "password", "credential"]):
        return '{"ok": true, "content": "[已脱敏]"}'
    return redact_text(output)

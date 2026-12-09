"""手机配对连接信息与二维码载荷。"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urlencode, urlparse


SCHEME = "lingshu"
PAIR_PATH = "pair"
DEFAULT_PORT = 17820


def build_pair_uri(*, host: str, port: int, invite: str) -> str:
    """生成安卓可扫码的配对 URI。

    格式：lingshu://pair?host=...&port=...&invite=...
    """
    query = urlencode(
        {
            "host": (host or "").strip(),
            "port": str(int(port)),
            "invite": (invite or "").strip().upper(),
        }
    )
    return f"{SCHEME}://{PAIR_PATH}?{query}"


def _decode_component(value: str) -> str:
    """百分号解码；非法编码抛 ValueError（与安卓 PairUri 对齐）。"""
    i = 0
    while i < len(value):
        if value[i] == "%":
            hexpart = value[i + 1 : i + 3]
            if len(hexpart) < 2 or any(c not in "0123456789abcdefABCDEF" for c in hexpart):
                raise ValueError("配对内容编码无效")
            i += 3
        else:
            i += 1
    return unquote(value, encoding="utf-8", errors="strict")


def _parse_query(query: str) -> dict[str, str]:
    """解析 query；非法百分号编码的参数整段跳过（与安卓对齐）。"""
    out: dict[str, str] = {}
    if not query:
        return out
    for part in query.split("&"):
        if not part:
            continue
        if "=" in part:
            key, _, value = part.partition("=")
        else:
            key, value = part, ""
        try:
            out[_decode_component(key)] = _decode_component(value)
        except ValueError:
            continue
    return out


def _parse_port(raw: Any, *, missing_default: bool = True) -> int:
    if raw is None:
        if missing_default:
            return DEFAULT_PORT
        raise ValueError("端口无效")
    if isinstance(raw, bool):
        raise ValueError("端口无效")
    if isinstance(raw, float):
        if not raw.is_integer():
            raise ValueError("端口无效")
        port = int(raw)
    elif isinstance(raw, int):
        port = raw
    else:
        text = str(raw).strip()
        if not text:
            return DEFAULT_PORT
        # 与安卓对齐：只接受纯十进制数字，拒绝 +17820、1_7820 等
        if not re.fullmatch(r"\d+", text):
            raise ValueError("端口无效")
        try:
            port = int(text)
        except ValueError as exc:
            raise ValueError("端口无效") from exc
    if port < 1 or port > 65535:
        raise ValueError("端口无效")
    return port


def parse_pair_uri(raw: str) -> dict[str, Any]:
    """解析配对 URI 或兼容 JSON 文本，返回 host/port/invite。"""
    text = (raw or "").strip()
    if not text:
        raise ValueError("配对内容为空")

    if text.startswith("{"):
        import json

        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("配对 JSON 无效")
        host = str(data.get("host") or "").strip()
        invite = str(data.get("invite") or data.get("code") or "").strip().upper()
        port = _parse_port(data.get("port"))
        if not host or not invite:
            raise ValueError("缺少 host 或 invite")
        return {"host": host, "port": port, "invite": invite}

    # 兼容 lingshu://pair?... 与 lingshu:pair?...
    normalized = text
    if normalized.lower().startswith("lingshu:pair?"):
        normalized = "lingshu://pair?" + normalized.split("?", 1)[1]
    parsed = urlparse(normalized)
    if parsed.scheme.lower() != SCHEME:
        raise ValueError("不是灵枢配对二维码")
    path = (parsed.path or "").lstrip("/")
    netloc = parsed.netloc or ""
    # urlparse('lingshu://pair?...') → netloc=pair, path=''
    target = path or netloc
    if target != PAIR_PATH:
        raise ValueError("不是灵枢配对二维码")
    # urlparse 已去掉 fragment；再保险去掉 query 内残留的 # 段
    query = parsed.query.split("#", 1)[0]
    qs = _parse_query(query)
    host = (qs.get("host") or "").strip()
    invite = (qs.get("invite") or qs.get("code") or "").strip().upper()
    # fragment 不应并入 invite（部分客户端会把 #frag 拼进末段）
    invite = invite.split("#", 1)[0].strip().upper()
    port = _parse_port(qs.get("port"))
    if not host or not invite:
        raise ValueError("缺少 host 或 invite")
    return {"host": host, "port": port, "invite": invite}


def connection_payload(
    *,
    host: str,
    port: int,
    invite: str,
    workdir: str,
    model: str,
    device_count: int,
    phone_enabled: bool = True,
) -> dict[str, Any]:
    """桌面连接区 / 状态接口共用的连接信息。"""
    uri = build_pair_uri(host=host, port=port, invite=invite)
    return {
        "brand": "灵枢",
        "phone_control_enabled": phone_enabled,
        "host": host,
        "port": port,
        "invite": invite,
        "pair_uri": uri,
        "workdir": workdir,
        "model": model,
        "device_count": device_count,
        "hint": "手机扫描二维码，或手动填写 IP / 端口 / 邀请码。局域网或 USB（phone-link）即可，无公网中继。",
    }

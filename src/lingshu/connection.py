"""手机配对连接信息与二维码载荷。"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse


SCHEME = "lingshu"
PAIR_PATH = "pair"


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
        try:
            port = int(data.get("port") or 17820)
        except (TypeError, ValueError) as exc:
            raise ValueError("端口无效") from exc
        if not host or not invite:
            raise ValueError("缺少 host 或 invite")
        if port < 1 or port > 65535:
            raise ValueError("端口无效")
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
    qs = parse_qs(query, keep_blank_values=True)
    host = (qs.get("host") or [""])[0].strip()
    invite = (qs.get("invite") or qs.get("code") or [""])[0].strip().upper()
    # fragment 不应并入 invite（部分客户端会把 #frag 拼进末段）
    invite = invite.split("#", 1)[0].strip().upper()
    raw_port = (qs.get("port") or ["17820"])[0]
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError("端口无效") from exc
    if not host or not invite:
        raise ValueError("缺少 host 或 invite")
    if port < 1 or port > 65535:
        raise ValueError("端口无效")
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

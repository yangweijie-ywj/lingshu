"""免注册配对：电脑保存邀请码，每台手机换发独立口令。"""

from __future__ import annotations

import json
import secrets
import string
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STORE_PATH = Path.home() / ".lingshu" / "companion.json"
_ALPHABET = string.ascii_uppercase + string.digits


def _new_invite() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(6))


@dataclass
class Device:
    id: str
    name: str
    token: str
    created_at: float = field(default_factory=time.time)
    kind: str = "phone"

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "token": self.token,
            "created_at": self.created_at,
            "kind": self.kind,
        }


class PairingStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or STORE_PATH
        self.invite = _new_invite()
        self.devices: list[Device] = []
        self.desktop_token: str = ""
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            self.ensure_desktop_token()
            self._save()
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            self.ensure_desktop_token()
            self._save()
            return
        invite = str(data.get("invite") or "").strip().upper()
        if len(invite) >= 4:
            self.invite = invite
        self.desktop_token = str(data.get("desktop_token") or "").strip()
        raw_devs = data.get("devices") or []
        self.devices = []
        if isinstance(raw_devs, list):
            for item in raw_devs:
                if not isinstance(item, dict):
                    continue
                token = str(item.get("token") or "")
                if not token:
                    continue
                self.devices.append(
                    Device(
                        id=str(item.get("id") or secrets.token_hex(4)),
                        name=str(item.get("name") or "手机"),
                        token=token,
                        created_at=float(item.get("created_at") or time.time()),
                        kind=str(item.get("kind") or "phone"),
                    )
                )
        self.ensure_desktop_token()
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "invite": self.invite,
            "desktop_token": self.desktop_token,
            "devices": [d.as_dict() for d in self.devices],
        }
        # 明文含 token：先写临时文件再替换，并收紧权限为 600
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
        tmp.replace(self.path)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def ensure_desktop_token(self) -> str:
        """本机桌面 App 使用的持久口令（不经过邀请码配对）。"""
        if not self.desktop_token:
            self.desktop_token = secrets.token_urlsafe(24)
        return self.desktop_token

    def rotate_invite(self) -> str:
        self.invite = _new_invite()
        self._save()
        return self.invite

    def tokens(self) -> list[str]:
        return [d.token for d in self.devices]

    def check_token(self, provided: str) -> bool:
        got = (provided or "").strip()
        if not got:
            return False
        if self.desktop_token and len(self.desktop_token) == len(got) and secrets.compare_digest(
            self.desktop_token, got
        ):
            return True
        for token in self.tokens():
            if len(token) == len(got) and secrets.compare_digest(token, got):
                return True
        return False

    def redeem(self, invite: str, name: str = "") -> Device:
        got = (invite or "").strip().upper()
        if len(self.invite) != len(got) or not secrets.compare_digest(self.invite, got):
            raise ValueError("邀请码无效")
        device = Device(
            id=secrets.token_hex(4),
            name=(name or "手机").strip() or "手机",
            token=secrets.token_urlsafe(24),
        )
        self.devices.append(device)
        self._save()
        return device

"""保持 USB 调试转发，手机可用 127.0.0.1 访问电脑上的灵枢。"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path


def _adb() -> str:
    env = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if env:
        candidate = Path(env) / "platform-tools" / "adb.exe"
        if candidate.is_file():
            return str(candidate)
        unix = Path(env) / "platform-tools" / "adb"
        if unix.is_file():
            return str(unix)
    found = shutil.which("adb")
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA")
    defaults = [
        Path(local_app) / "Android" / "Sdk" / "platform-tools" / "adb.exe" if local_app else None,
        Path.home() / "Library" / "Android" / "sdk" / "platform-tools" / "adb",
        Path.home() / "Android" / "Sdk" / "platform-tools" / "adb",
    ]
    for candidate in defaults:
        if candidate is not None and candidate.is_file():
            return str(candidate)
    raise FileNotFoundError(
        "未找到 adb。请安装 Android platform-tools（或设置 ANDROID_HOME），并保证手机开着 USB 调试。"
    )


def keep_reverse(*, port: int = 17820, interval: float = 3.0) -> None:
    adb = _adb()
    print("灵枢手机链路：把电脑端口转发到手机 127.0.0.1")
    print(f"  adb      {adb}")
    print(f"  端口     {port}")
    print("请保持 USB 连接。断开后重新插上会自动恢复。Ctrl+C 停止。")
    while True:
        try:
            subprocess.run([adb, "reverse", f"tcp:{port}", f"tcp:{port}"], capture_output=True, text=True, timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            pass
        time.sleep(interval)

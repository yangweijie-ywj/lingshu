"""会话日志：记录对话到 JSONL（已脱敏）。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from lingshu.redact import redact_text


class SessionLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = path.open("a", encoding="utf-8")

    def write(self, role: str, content: str) -> None:
        entry = {
            "timestamp": datetime.now().isoformat(),
            "role": role,
            "content": redact_text(content),
        }
        self.fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.fh.flush()

    def close(self) -> None:
        self.fh.close()

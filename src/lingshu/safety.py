"""Shell 安全策略：拒绝清单 + 需确认清单。"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 去掉引号后的路径，便于识别 rm '/'、rm "/"
_STRIP_QUOTES = re.compile(r"""['"]""")

_DENY = [
    # rm -rf / 及短选项组合（含引号包裹的 /、~、$HOME）
    re.compile(r"rm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+(/|\*|$|~|\$HOME|\$\{HOME\})", re.I),
    re.compile(r"rm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*f[a-zA-Z]*r[a-zA-Z]*\s+(/|\*|$|~|\$HOME|\$\{HOME\})", re.I),
    re.compile(r"rm\s+-rf\s+(/|\*|$|~|\$HOME|\$\{HOME\})", re.I),
    re.compile(r"rm\s+-rf\s+/\*", re.I),
    # 拆开写法和长选项：rm -r -f /、rm --recursive --force /
    re.compile(r"rm\s+(-[rf]+\s+)+(/|\*|/\*|~|\$HOME|\$\{HOME\})", re.I),
    re.compile(
        r"rm\s+(?:(?:-[rf]+|--recursive|--force|--no-preserve-root)\s+)+(/|\*|/\*|~|\$HOME|\$\{HOME\})",
        re.I,
    ),
    re.compile(r"rm\s+--no-preserve-root", re.I),
    # 递归删除根或家目录的其它写法
    re.compile(
        r"rm\s+(?:(?:-\w+|--[\w-]+)\s+)*(?:/|~|\$HOME|\$\{HOME\})(?:\s|$)",
        re.I,
    ),
    re.compile(r"mkfs(\.\w+)?\b", re.I),
    re.compile(r"\bformat\s+[a-z]:", re.I),
    re.compile(r"\bdd\s+.*\bof\s*=\s*/dev/", re.I),
    re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*;\s*\}", re.I),
    re.compile(r"\b(shutdown|reboot|halt|poweroff)\b", re.I),
    re.compile(r"\bdiskpart\b", re.I),
    re.compile(r"remove-item\s+.*(-recurse|-r)\b.*(\s|^)(c:\\|/)\s*$", re.I),
    re.compile(r"remove-item\s+.*\s+-path\s+['\"]?(c:\\|/|/)['\"]?", re.I),
    re.compile(r"del\s+/[sf]\s+[a-z]:\\?\s*$", re.I),
    re.compile(r"del\s+/[sfq ]+\s*[a-z]:\\", re.I),
    re.compile(r"rd\s+/s\s+.\\s*$", re.I),
    re.compile(r"rd\s+/s\s+/q\s+[a-z]:\\", re.I),
    re.compile(r"cipher\s+/w:", re.I),
    re.compile(r"reg\s+delete\s+hk(lm|cu|cr)\\", re.I),
    re.compile(r"\bsudo\s+rm\b", re.I),
    re.compile(r">\s*/dev/sd[a-z]", re.I),
    re.compile(r"\bcurl\b.+\|\s*(ba)?sh\b", re.I),
    re.compile(r"\bwget\b.+\|\s*(ba)?sh\b", re.I),
    re.compile(r"invoke-expression\s*\(.*download", re.I),
    re.compile(r"iex\s*\(.*downloadstring", re.I),
]

_CONFIRM = [
    re.compile(r"\brm\b", re.I),
    re.compile(r"\brmdir\b", re.I),
    re.compile(r"\bunlink\b", re.I),
    re.compile(r"\bdel\b", re.I),
    re.compile(r"\berase\b", re.I),
    re.compile(r"remove-item\b", re.I),
    # find -delete
    re.compile(r"\bfind\b.+\s-delete\b", re.I),
    # python shutil.rmtree（含 -c 一行脚本）
    re.compile(r"\b(python3?|py)\b.*\bshutil\.rmtree\b", re.I),
    re.compile(r"\brmtree\s*\(", re.I),
    # node 删除：fs.rmSync / require('fs').rmSync / unlinkSync
    re.compile(r"\bnode\b.+\b(rmSync|unlinkSync)\b", re.I),
    re.compile(r"\bfs\.(rmSync|rm|unlinkSync|unlink)\s*\(", re.I),
    re.compile(r"\)\.(rmSync|unlinkSync)\s*\(", re.I),
    # dd 写文件（非 /dev/ 的 of= 在 deny 之外仍需确认）
    re.compile(r"\bdd\b.+\bof\s*=", re.I),
    # 用空设备/tee 覆盖文件
    re.compile(r"\bcp\b.+/dev/null\b", re.I),
    re.compile(r"\btee\b", re.I),
    # 移动/覆盖可能离开工作区
    re.compile(r"\bmv\b", re.I),
    # shell 重定向写/清空文件：cmd > file（排除 >> 追加、2>&1、>/dev/null）
    re.compile(r"(^|[\s;|&])>\s*(?!>|/dev/null\b|&)[^\s|&;]+", re.I),
    re.compile(r"\btruncate\s+(-s|--size)\s*0\b", re.I),
    re.compile(r"git\s+reset\s+--hard", re.I),
    re.compile(r"git\s+clean\b", re.I),
    re.compile(r"git\s+restore\b", re.I),
    re.compile(r"git\s+checkout\s+--\s", re.I),
    re.compile(r"git\s+push\s+.*--force", re.I),
    re.compile(r"git\s+push\s+-f\b", re.I),
    re.compile(r"\bdrop\s+(table|database|schema)\b", re.I),
    re.compile(r"\btruncate\s+table\b", re.I),
    re.compile(r"\bdelete\s+from\b", re.I),
    re.compile(r"chmod\s+-R\s+777", re.I),
    re.compile(r"\bmkfs\b", re.I),
    re.compile(r"pip\s+uninstall", re.I),
    re.compile(r"npm\s+uninstall\s+-g", re.I),
    re.compile(r"\bkill\s+-9\b", re.I),
    re.compile(r"stop-process\b", re.I),
    re.compile(r"\bformat-volume\b", re.I),
]


@dataclass(frozen=True)
class ShellDecision:
    allowed: bool
    needs_confirm: bool
    reason: str = ""


def normalize_command(command: str) -> str:
    # 折叠空白，并去掉路径两侧的引号，使 rm '/' 与 rm / 同等识别
    collapsed = " ".join(command.strip().split())
    return _STRIP_QUOTES.sub("", collapsed)


def inspect_shell(command: str) -> ShellDecision:
    text = normalize_command(command)
    if not text:
        return ShellDecision(False, False, "空命令")
    for pat in _DENY:
        if pat.search(text):
            return ShellDecision(False, False, f"拒绝执行高危命令（匹配安全策略）: {text}")
    for pat in _CONFIRM:
        if pat.search(text):
            return ShellDecision(True, True, f"该命令可能有破坏性，需要确认: {text}")
    return ShellDecision(True, False, "")

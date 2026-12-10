"""工作区改动审阅：按文件列出 git 改动（含未跟踪新文件）。"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

_MAX_FILE_DIFF = 64_000
_MAX_FILES = 200
_MAX_UNTRACKED_BYTES = 256_000


def collect_workspace_diff(workdir: Path) -> dict[str, Any]:
    """返回 Codex 式审阅数据：files[{path,status,staged,diff}]。

    workdir 可以是仓库根或其子目录；改动按仓库根列出整个工作区。
    """
    start = Path(workdir).expanduser().resolve()
    payload: dict[str, Any] = {
        "workdir": str(start),
        "is_git": False,
        "files": [],
        "error": None,
    }
    repo_root = _git_toplevel(start)
    if repo_root is None:
        payload["error"] = "当前工作目录不是 git 仓库"
        return payload
    payload["is_git"] = True
    payload["git_root"] = str(repo_root)

    code, out, err = _run_git(repo_root, ["status", "--porcelain=v1", "-uall"])
    if code != 0:
        payload["error"] = (err or out or "git status 失败").strip()
        return payload

    files: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_line in (out or "").splitlines():
        if not raw_line.strip():
            continue
        entry = _parse_status_line(raw_line)
        if entry is None:
            continue
        path = entry["path"]
        if path in seen:
            continue
        seen.add(path)
        if len(files) >= _MAX_FILES:
            break
        diff_text = _file_diff(repo_root, path, entry["status"])
        files.append(
            {
                "path": path,
                "status": entry["status"],
                "staged": entry["staged"],
                "diff": diff_text,
            }
        )

    payload["files"] = files
    return payload


def _git_toplevel(start: Path) -> Path | None:
    """用 git rev-parse --show-toplevel 解析仓库根；不在任何仓库内则返回 None。"""
    code, out, _err = _run_git(start, ["rev-parse", "--show-toplevel"])
    if code != 0:
        return None
    top = (out or "").strip()
    if not top:
        return None
    try:
        return Path(top).resolve()
    except OSError:
        return None


def _parse_status_line(line: str) -> dict[str, Any] | None:
    # XY PATH 或 XY ORIG -> PATH（重命名）
    if len(line) < 4:
        return None
    x, y = line[0], line[1]
    rest = line[3:]
    if " -> " in rest:
        path = rest.split(" -> ", 1)[1].strip()
    else:
        path = rest.strip()
    if path.startswith('"') and path.endswith('"'):
        path = _unescape_git_path(path[1:-1])
    if not path:
        return None

    staged = x not in {" ", "?"}
    if x == "?" or y == "?":
        status = "untracked"
        staged = False
    elif x == "D" or y == "D":
        status = "deleted"
    elif x == "A" or y == "A":
        status = "added"
    elif x == "R" or y == "R":
        status = "renamed"
    elif x == "M" or y == "M":
        status = "modified"
    else:
        status = "modified"
    return {"path": path, "status": status, "staged": staged}


def _unescape_git_path(value: str) -> str:
    # git 对非 ASCII 路径可能用 C 风格转义
    try:
        return bytes(value, "utf-8").decode("unicode_escape").encode("latin1").decode("utf-8")
    except (UnicodeDecodeError, UnicodeEncodeError, ValueError):
        return value


def _file_diff(root: Path, rel: str, status: str) -> str:
    if status == "untracked":
        return _untracked_diff(root, rel)
    # 相对 HEAD：覆盖已暂存与未暂存的已跟踪改动
    code, out, err = _run_git(root, ["diff", "HEAD", "--", rel])
    text = out or ""
    if code != 0 and not text:
        text = err or ""
    if not text.strip() and status == "added":
        # 已暂存的新文件在部分状态下 diff HEAD 可能为空，再试 cached
        code2, out2, _ = _run_git(root, ["diff", "--cached", "--", rel])
        if code2 == 0 and out2:
            text = out2
    return (text or "")[:_MAX_FILE_DIFF]


def _untracked_diff(root: Path, rel: str) -> str:
    path = (root / rel).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return f"diff --git a/{rel} b/{rel}\n--- /dev/null\n+++ b/{rel}\n@@ 路径越界 @@\n"
    if not path.is_file():
        if path.is_dir():
            return f"diff --git a/{rel} b/{rel}\n--- /dev/null\n+++ b/{rel}\n@@ 未跟踪目录 @@\n"
        return ""
    try:
        size = path.stat().st_size
    except OSError as exc:
        return f"无法读取 {rel}: {exc}"
    if size > _MAX_UNTRACKED_BYTES:
        return (
            f"diff --git a/{rel} b/{rel}\n"
            f"--- /dev/null\n+++ b/{rel}\n"
            f"@@ 文件过大（{size} bytes），未展开内容 @@\n"
        )
    # 优先用 git --no-index（Windows Git 也认 /dev/null）
    code, out, err = _run_git(
        root,
        ["diff", "--no-index", "--", "/dev/null", rel],
        check=False,
    )
    # --no-index 有差异时退出码为 1
    text = out or ""
    if text.strip():
        return text[:_MAX_FILE_DIFF]
    if code not in {0, 1}:
        return _synthetic_new_file_diff(rel, path)[:_MAX_FILE_DIFF]
    if err and not text:
        return _synthetic_new_file_diff(rel, path)[:_MAX_FILE_DIFF]
    return _synthetic_new_file_diff(rel, path)[:_MAX_FILE_DIFF]


def _synthetic_new_file_diff(rel: str, path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return f"无法读取 {rel}: {exc}"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return (
            f"diff --git a/{rel} b/{rel}\n"
            f"new file mode 100644\n"
            f"--- /dev/null\n+++ b/{rel}\n"
            f"@@ 二进制或非 UTF-8 文件（{len(raw)} bytes）@@\n"
        )
    lines = text.splitlines()
    body = "".join(f"+{line}\n" for line in lines)
    if text and not text.endswith("\n"):
        # 与 unified diff 习惯一致：最后一行无换行时仍输出内容
        pass
    n = len(lines) if lines else 0
    header = (
        f"diff --git a/{rel} b/{rel}\n"
        f"new file mode 100644\n"
        f"--- /dev/null\n"
        f"+++ b/{rel}\n"
        f"@@ -0,0 +1,{n} @@\n"
        if n
        else (
            f"diff --git a/{rel} b/{rel}\n"
            f"new file mode 100644\n"
            f"--- /dev/null\n"
            f"+++ b/{rel}\n"
            f"@@ -0,0 +0,0 @@\n"
        )
    )
    return header + body


def _run_git(root: Path, argv: list[str], *, check: bool = True) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(
            ["git", "-c", "core.quotepath=false", *argv],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except FileNotFoundError:
        return 127, "", "未找到 git 可执行文件"
    except subprocess.TimeoutExpired:
        return 124, "", "git 命令超时"
    return completed.returncode, completed.stdout or "", completed.stderr or ""

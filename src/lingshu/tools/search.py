"""搜索工具：glob / grep。"""

from __future__ import annotations

import re
from pathlib import Path

from lingshu.tools.base import ToolContext, ToolRegistry, ToolSpec, err, ok, safe_path

_MAX_MATCHES = 500


def _inside_workdir(workdir: Path, path: Path) -> bool:
    """确认 path 解析后仍在 workdir 内；符号链接越界则 False。"""
    work = workdir.resolve()
    try:
        # 对符号链接：先判断 link 本身是否在 workdir，再 resolve 目标
        if path.is_symlink():
            try:
                path.relative_to(work)
            except ValueError:
                return False
        resolved = path.resolve()
        resolved.relative_to(work)
        return True
    except (ValueError, OSError):
        return False


def _is_safe_file(workdir: Path, path: Path) -> bool:
    if path.is_symlink():
        return False
    if not path.is_file():
        return False
    return _inside_workdir(workdir, path)


def _glob(ctx: ToolContext, args: dict) -> str:
    pattern = str(args.get("pattern") or "").strip()
    if not pattern:
        return err("pattern 不能为空")
    try:
        matches = list(ctx.workdir.glob(pattern))
    except ValueError as exc:
        return err(f"glob 模式无效: {exc}")

    files = []
    dirs = []
    work = ctx.workdir.resolve()
    for path in matches[:_MAX_MATCHES]:
        if path.is_symlink():
            continue
        if not _inside_workdir(work, path):
            continue
        try:
            rel = str(path.relative_to(work)).replace("\\", "/")
            if path.is_dir():
                dirs.append(rel)
            else:
                files.append(rel)
        except ValueError:
            continue

    return ok(
        pattern=pattern,
        files=files,
        directories=dirs,
        total=len(files) + len(dirs),
        truncated=len(matches) > _MAX_MATCHES,
    )


def _grep(ctx: ToolContext, args: dict) -> str:
    pattern = str(args.get("pattern") or "").strip()
    path_arg = str(args.get("path") or "").strip()
    if not pattern:
        return err("pattern 不能为空")
    if not path_arg:
        path_arg = "."

    try:
        regex = re.compile(pattern)
    except re.error as exc:
        return err(f"正则表达式无效: {exc}")

    base = safe_path(ctx, path_arg)
    if not base.exists():
        return err(f"路径不存在: {path_arg}")

    work = ctx.workdir.resolve()
    if base.is_file():
        if base.is_symlink() or not _inside_workdir(work, base):
            return err(f"路径越出工作目录: {path_arg}")
        files_to_search = [base]
    else:
        files_to_search = []
        for p in base.rglob("*"):
            if p.is_symlink():
                continue
            if not _is_safe_file(work, p):
                continue
            files_to_search.append(p)

    matches: list[dict] = []
    for file_path in files_to_search:
        try:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue

        lines = text.splitlines()
        for i, line in enumerate(lines, start=1):
            if regex.search(line):
                matches.append({
                    "file": str(file_path.relative_to(work)).replace("\\", "/"),
                    "line": i,
                    "content": line[:200],
                })
            if len(matches) >= _MAX_MATCHES:
                break
        if len(matches) >= _MAX_MATCHES:
            break

    return ok(
        pattern=pattern,
        path=path_arg,
        matches=matches,
        total=len(matches),
        truncated=len(matches) >= _MAX_MATCHES,
    )


def register(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="glob",
            description="用 glob 模式列出工作目录内的文件与目录，如 '**/*.py'。",
            parameters={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "glob 模式"},
                },
                "required": ["pattern"],
            },
            handler=_glob,
        )
    )
    registry.register(
        ToolSpec(
            name="grep",
            description="在文件中搜索正则表达式。path 为文件或目录（默认当前目录）。",
            parameters={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "正则表达式"},
                    "path": {"type": "string", "description": "搜索路径（文件或目录）"},
                },
                "required": ["pattern"],
            },
            handler=_grep,
        )
    )

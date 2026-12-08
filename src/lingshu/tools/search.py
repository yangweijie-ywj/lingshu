"""搜索工具：glob / grep。"""

from __future__ import annotations

import re
from pathlib import Path

from lingshu.tools.base import ToolContext, ToolRegistry, ToolSpec, err, ok, safe_path

_MAX_MATCHES = 500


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
    for path in matches[:_MAX_MATCHES]:
        try:
            rel = str(path.relative_to(ctx.workdir)).replace("\\", "/")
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

    if base.is_file():
        files_to_search = [base]
    else:
        files_to_search = [p for p in base.rglob("*") if p.is_file()]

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
                    "file": str(file_path.relative_to(ctx.workdir)).replace("\\", "/"),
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

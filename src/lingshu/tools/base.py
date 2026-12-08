"""工具基础设施：注册、执行、上下文。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from lingshu.redact import redact_tool_output


class ConfirmFn(Protocol):
    def __call__(self, message: str) -> bool: ...


class CommandRunner(Protocol):
    """执行一条 shell 命令并返回 (exit_code, stdout, stderr)。"""

    def __call__(self, command: str, cwd: Path, timeout: float) -> tuple[int, str, str]: ...


@dataclass
class ToolContext:
    workdir: Path
    confirm_shell: bool = True
    confirm: ConfirmFn | None = None
    auto_approve: bool = False
    runner: CommandRunner | None = None


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[ToolContext, dict[str, Any]], str]

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def schemas(self) -> list[dict[str, Any]]:
        return [t.openai_schema() for t in self._tools.values()]

    def names(self) -> list[str]:
        return list(self._tools)

    def execute(self, ctx: ToolContext, name: str, arguments: dict[str, Any] | str) -> str:
        spec = self._tools.get(name)
        if spec is None:
            return json.dumps({"ok": False, "error": f"未知工具: {name}"}, ensure_ascii=False)
        if isinstance(arguments, str):
            raw = arguments.strip() or "{}"
            try:
                args = json.loads(raw)
            except json.JSONDecodeError:
                return json.dumps(
                    {"ok": False, "error": f"工具参数不是合法 JSON: {raw[:200]}"},
                    ensure_ascii=False,
                )
        else:
            args = arguments
        if not isinstance(args, dict):
            return json.dumps({"ok": False, "error": "工具参数必须是对象"}, ensure_ascii=False)
        try:
            result = spec.handler(ctx, args)
        except Exception as exc:
            result = json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        path = str(args.get("path") or "")
        return redact_tool_output(path, result)


def safe_path(ctx: ToolContext, rel: str) -> Path:
    """将用户给定路径解析到 workdir 内；越界则抛错。"""
    if not rel or not str(rel).strip():
        raise ValueError("path 不能为空")
    raw = Path(rel)
    work = ctx.workdir.resolve()
    candidate = raw if raw.is_absolute() else (work / raw)
    resolved = candidate.resolve()
    try:
        resolved.relative_to(work)
    except ValueError as exc:
        raise ValueError(f"路径越出工作目录: {rel}") from exc
    return resolved


def ok(**kwargs: Any) -> str:
    payload = {"ok": True, **kwargs}
    return json.dumps(payload, ensure_ascii=False, indent=2)


def err(message: str, **kwargs: Any) -> str:
    payload = {"ok": False, "error": message, **kwargs}
    return json.dumps(payload, ensure_ascii=False, indent=2)

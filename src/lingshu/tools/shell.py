"""Shell 工具：run_shell / git_status / git_diff。"""

from __future__ import annotations

import subprocess
from pathlib import Path

from lingshu.safety import inspect_shell
from lingshu.tools.base import ToolContext, ToolRegistry, ToolSpec, err, ok

_TIMEOUT = 60
_MAX_OUTPUT = 32_000


def _run_shell(ctx: ToolContext, args: dict) -> str:
    command = str(args.get("command") or "").strip()
    if not command:
        return err("command 不能为空")
    decision = inspect_shell(command)
    if not decision.allowed:
        return err(decision.reason)
    if decision.needs_confirm and ctx.confirm_shell and not ctx.auto_approve:
        if ctx.confirm is None or not ctx.confirm(decision.reason):
            return err("用户拒绝执行该命令", command=command)

    runner = ctx.runner or _host_runner
    try:
        code, stdout, stderr = runner(command, ctx.workdir, _TIMEOUT)
    except subprocess.TimeoutExpired:
        return err(f"命令超时（{_TIMEOUT}s）", command=command)
    except OSError as exc:
        return err(str(exc), command=command)

    return ok(
        command=command,
        exit_code=code,
        stdout=(stdout or "")[:_MAX_OUTPUT],
        stderr=(stderr or "")[:_MAX_OUTPUT],
        cwd=str(ctx.workdir),
    )


def _host_runner(command: str, cwd: Path, timeout: float) -> tuple[int, str, str]:
    completed = subprocess.run(
        command,
        shell=True,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        env=_sanitized_env(),
    )
    return completed.returncode, completed.stdout or "", completed.stderr or ""


def _sanitized_env() -> dict[str, str]:
    """传给子进程的环境：保留 PATH 等，去掉明显密钥以免命令回显。"""
    import os

    drop = {
        "LINGSHU_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "AZURE_OPENAI_API_KEY",
    }
    return {k: v for k, v in os.environ.items() if k not in drop}


def _git_status(ctx: ToolContext, args: dict) -> str:
    return _git(ctx, ["status", "--short", "--branch"])


def _git_diff(ctx: ToolContext, args: dict) -> str:
    staged = bool(args.get("staged") or False)
    cmd = ["diff"]
    if staged:
        cmd.append("--cached")
    path = str(args.get("path") or "").strip()
    if path:
        cmd.extend(["--", path])
    return _git(ctx, cmd)


def _git(ctx: ToolContext, argv: list[str]) -> str:
    # 工作目录可能是仓库子目录：用 rev-parse 判断，不要只查本地 .git
    try:
        probe = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(ctx.workdir),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except FileNotFoundError:
        return err("未找到 git 可执行文件")
    except subprocess.TimeoutExpired:
        return err("git 命令超时")
    if probe.returncode != 0 or not (probe.stdout or "").strip():
        return err("当前工作目录不是 git 仓库")
    try:
        completed = subprocess.run(
            ["git", *argv],
            cwd=str(ctx.workdir),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except FileNotFoundError:
        return err("未找到 git 可执行文件")
    except subprocess.TimeoutExpired:
        return err("git 命令超时")
    out = ((completed.stdout or "") + (completed.stderr or ""))[:_MAX_OUTPUT]
    if completed.returncode != 0:
        return err(out.strip() or "git 失败", exit_code=completed.returncode)
    return ok(command="git " + " ".join(argv), output=out)


def register(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="run_shell",
            description=(
                "在项目工作目录中执行 shell 命令（Windows 为 cmd）。"
                "高危命令会被拒绝；删除/重置类命令需要确认。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                },
                "required": ["command"],
            },
            handler=_run_shell,
        )
    )
    registry.register(
        ToolSpec(
            name="git_status",
            description="查看 git status（短格式）。",
            parameters={"type": "object", "properties": {}},
            handler=_git_status,
        )
    )
    registry.register(
        ToolSpec(
            name="git_diff",
            description="查看 git diff。staged=true 时看暂存区。",
            parameters={
                "type": "object",
                "properties": {
                    "staged": {"type": "boolean"},
                    "path": {"type": "string"},
                },
            },
            handler=_git_diff,
        )
    )

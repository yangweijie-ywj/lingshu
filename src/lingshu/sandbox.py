"""工具执行沙箱：命令在受限容器里跑，模型 Key 永不进入沙箱。"""

from __future__ import annotations

import subprocess
from pathlib import Path

DOCKER_IMAGE = "python:3.12-slim"
_MOUNT_TARGET = "/work"
_HOST_UID_GID = "65534:65534"


def build_command(workdir: Path, command: str, *, image: str = DOCKER_IMAGE) -> list[str]:
    """构造 docker run 参数：把 workdir 读写挂进容器，在其中执行 command。

    返回 argv 列表，调用方必须用列表形式传给 subprocess（不经 shell）。
    """
    if not command.strip():
        raise ValueError("command 不能为空")
    source = workdir.resolve()
    if not source.is_dir():
        raise ValueError(f"工作目录不存在: {source}")
    if "," in str(source) or "=" in str(source):
        raise ValueError("工作目录路径不能包含逗号或等号（Docker 挂载限制）")
    return [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "128",
        "--memory",
        "512m",
        "--cpus",
        "1.0",
        "--user",
        _HOST_UID_GID,
        "--tmpfs",
        "/tmp:rw,size=64m",
        "--mount",
        f"type=bind,source={source},target={_MOUNT_TARGET}",
        "--workdir",
        _MOUNT_TARGET,
        image,
        "sh",
        "-c",
        command,
    ]


class DockerRunner:
    """CommandRunner：每条命令一个一次性容器，用完即删。"""

    def __init__(self, *, image: str = DOCKER_IMAGE, startup_timeout: float = 20.0) -> None:
        self.image = image
        self.startup_timeout = startup_timeout

    def __call__(self, command: str, cwd: Path, timeout: float) -> tuple[int, str, str]:
        argv = build_command(cwd, command, image=self.image)
        try:
            completed = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout + self.startup_timeout,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("未找到 docker，无法在沙箱中执行命令") from exc
        return completed.returncode, completed.stdout or "", completed.stderr or ""

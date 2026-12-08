"""配置加载：CLI 参数 > 环境变量 > lingshu.toml > ~/.lingshu/config.toml > 默认值。"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o"
MAX_ITERATIONS_CAP = 200


def _read_toml(path: Path) -> dict:
    if not path.is_file():
        return {}
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    return data if isinstance(data, dict) else {}


def _merge(dst: dict, src: dict) -> dict:
    for key, value in src.items():
        if value is not None and value != "":
            dst[key] = value
    return dst


@dataclass
class Settings:
    api_key: str = ""
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    workdir: Path = field(default_factory=lambda: Path.cwd())
    confirm_shell: bool = True
    save_sessions: bool = False
    max_iterations: int = 20
    config_path: Path | None = None

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key.strip())

    def masked_key(self) -> str:
        key = self.api_key.strip()
        if not key:
            return "(未配置)"
        if len(key) <= 8:
            return "***"
        return f"{key[:4]}…{key[-4:]}"

    def sessions_dir(self) -> Path:
        return self.workdir / ".lingshu" / "sessions"


def load_settings(
    *,
    workdir: str | Path | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    confirm_shell: bool | None = None,
    save_sessions: bool | None = None,
) -> Settings:
    """加载配置，优先级：CLI > 环境变量 > 项目配置 > 用户配置 > 默认值。"""
    cwd = Path(workdir).expanduser().resolve() if workdir else Path.cwd().resolve()

    data: dict = {
        "base_url": DEFAULT_BASE_URL,
        "model": DEFAULT_MODEL,
        "confirm_shell": True,
        "save_sessions": False,
        "max_iterations": 20,
    }
    used_config: Path | None = None

    user_cfg = Path.home() / ".lingshu" / "config.toml"
    project_cfg_candidates = [
        cwd / "lingshu.toml",
        cwd / ".lingshu" / "config.toml",
    ]
    for path in (user_cfg, *project_cfg_candidates):
        parsed = _read_toml(path)
        if parsed:
            _merge(data, parsed)
            used_config = path

    env_map = {
        "api_key": os.environ.get("LINGSHU_API_KEY") or os.environ.get("OPENAI_API_KEY") or "",
        "base_url": os.environ.get("LINGSHU_BASE_URL") or "",
        "model": os.environ.get("LINGSHU_MODEL") or "",
        "workdir": os.environ.get("LINGSHU_WORKDIR") or "",
    }
    _merge(data, {k: v for k, v in env_map.items() if v})

    if api_key:
        data["api_key"] = api_key
    if base_url:
        data["base_url"] = base_url
    if model:
        data["model"] = model
    if confirm_shell is not None:
        data["confirm_shell"] = confirm_shell
    if save_sessions is not None:
        data["save_sessions"] = save_sessions

    wd = Path(str(data.get("workdir") or cwd)).expanduser()
    if not wd.is_absolute():
        wd = (cwd / wd).resolve()
    else:
        wd = wd.resolve()

    max_iter = int(data.get("max_iterations") or 20)
    max_iter = max(1, min(max_iter, MAX_ITERATIONS_CAP))

    return Settings(
        api_key=str(data.get("api_key") or ""),
        base_url=str(data.get("base_url") or DEFAULT_BASE_URL).rstrip("/"),
        model=str(data.get("model") or DEFAULT_MODEL),
        workdir=wd,
        confirm_shell=bool(data.get("confirm_shell", True)),
        save_sessions=bool(data.get("save_sessions", False)),
        max_iterations=max_iter,
        config_path=used_config,
    )

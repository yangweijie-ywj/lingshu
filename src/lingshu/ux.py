"""终端 UI：Rich 主题、banner、UTF-8 配置。"""

from __future__ import annotations

import sys
from rich.console import Console
from rich.theme import Theme

from lingshu import __brand__, __version__

_THEME = Theme(
    {
        "brand": "bold cyan",
        "prompt": "bold green",
        "hint": "dim",
        "muted": "dim",
        "warn": "bold yellow",
        "error": "bold red",
    }
)

KEY_HELP = """
[hint]配置 API Key（任选其一）：

  1. 环境变量： LINGSHU_API_KEY 或 OPENAI_API_KEY
  2. 项目配置： lingshu.toml
  3. 用户配置： ~/.lingshu/config.toml

示例（PowerShell）：
  $env:LINGSHU_API_KEY = "sk-proj-..."
  lingshu

示例（Bash）：
  export LINGSHU_API_KEY="sk-proj-..."
  lingshu

本地模型（Ollama / vLLM）：
  export LINGSHU_API_KEY="ollama"
  export LINGSHU_BASE_URL="http://127.0.0.1:11434/v1"
  export LINGSHU_MODEL="qwen2.5-coder"
  lingshu
[/hint]
"""


def make_console() -> Console:
    return Console(theme=_THEME, highlight=False)


def ensure_utf8() -> None:
    """尽量将 stdout/stderr 切到 UTF-8（Windows 中文环境）。"""
    if sys.platform == "win32":
        try:
            import io
            import codecs

            if sys.stdout.encoding != "utf-8":
                sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
            if sys.stderr.encoding != "utf-8":
                sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
        except Exception:
            pass


def banner(console: Console, workdir: str, model: str, has_key: bool) -> None:
    status = "[green]✓[/green]" if has_key else "[yellow]未配置密钥[/yellow]"
    console.print(
        f"[brand]{__brand__}[/brand] {__version__}  {status}\n"
        f"[hint]工作目录：{workdir}[/hint]\n"
        f"[hint]模型：{model}[/hint]\n"
        f"[hint]输入 /help 查看命令，/exit 退出[/hint]\n"
    )


def print_hint(console: Console, text: str) -> None:
    console.print(f"[hint]{text}[/hint]")


def print_error(console: Console, text: str) -> None:
    console.print(f"[error]错误：{text}[/error]")


def print_tool(console: Console, name: str, preview: str) -> None:
    console.print(f"  [dim]▸ {name}[/dim]  [muted]{preview}[/muted]")


def print_markdown(console: Console, text: str) -> None:
    from rich.markdown import Markdown

    console.print(Markdown(text))

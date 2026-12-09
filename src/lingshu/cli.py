"""灵枢命令行入口。"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
import sys
from typing import Optional

import typer
from rich.prompt import Confirm, Prompt

from lingshu import __brand__, __version__
from lingshu.agent import Agent
from lingshu.config import Settings, load_settings
from lingshu.llm import LLMError, OpenAICompatClient, scripted_write_hello
from lingshu.session import SessionLog
from lingshu.ux import KEY_HELP, banner, ensure_utf8, make_console, print_error, print_hint, print_tool

app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
    pretty_exceptions_show_locals=False,
    help="灵枢 — 中文优先的终端 AI 编程助手。子命令：desktop / serve / phone-link / cloud / repl",
)

commands = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
    help="灵枢子命令",
)

COMMAND_NAMES = {"repl", "serve", "desktop", "phone-link", "cloud"}


def main() -> None:
    ensure_utf8()
    argv = sys.argv[1:]
    if argv and argv[0] in COMMAND_NAMES:
        commands(args=argv, prog_name="lingshu")
        return
    app(prog_name="lingshu")


@app.command()
def entry(
    prompt: Optional[str] = typer.Argument(None, help="一次性任务；省略则进入交互"),
    workdir: Optional[Path] = typer.Option(None, "--workdir", "-w", help="项目工作目录"),
    model: Optional[str] = typer.Option(None, "--model", "-m", help="模型名"),
    base_url: Optional[str] = typer.Option(None, "--base-url", help="OpenAI 兼容接口根路径"),
    yes: bool = typer.Option(False, "--yes", "-y", help="自动批准需确认的 shell 命令"),
    mock: bool = typer.Option(False, "--mock", help="使用内置脚本模型，不访问网络"),
    save_session: bool = typer.Option(False, "--save-session", help="将会话写入 .lingshu/sessions/"),
    version: bool = typer.Option(False, "--version", help="显示版本并退出"),
) -> None:
    """灵枢 — 中文优先的终端 AI 编程助手。子命令：desktop / serve / phone-link / cloud / repl。"""
    if version:
        typer.echo(f"{__brand__} {__version__}")
        raise typer.Exit(0)
    settings = load_settings(
        workdir=workdir,
        model=model,
        base_url=base_url,
        save_sessions=save_session or None,
    )
    if yes:
        settings.confirm_shell = False
    _run(settings, prompt=prompt, mock=mock, auto_approve=yes)


@commands.command("repl")
def repl_cmd(
    workdir: Optional[Path] = typer.Option(None, "--workdir", "-w"),
    model: Optional[str] = typer.Option(None, "--model", "-m"),
    mock: bool = typer.Option(False, "--mock"),
) -> None:
    """进入交互模式。"""
    settings = load_settings(workdir=workdir, model=model)
    _run(settings, prompt=None, mock=mock, auto_approve=False)


def _run(settings: Settings, *, prompt: str | None, mock: bool, auto_approve: bool) -> None:
    console = make_console()
    session: SessionLog | None = None
    if settings.save_sessions:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        session = SessionLog(settings.sessions_dir() / f"{stamp}.jsonl")

    if mock:
        llm = scripted_write_hello()
        print_hint(console, "已启用 --mock：使用脚本化模型，不会请求网络。")
    else:
        llm = OpenAICompatClient(settings)

    def confirm(message: str) -> bool:
        if auto_approve:
            return True
        return Confirm.ask(f"[warn]{message}[/warn]\n允许执行？", default=False, console=console)

    agent = Agent(
        settings,
        llm,
        confirm=confirm,
        auto_approve=auto_approve,
        session=session,
    )

    if prompt is not None:
        if not mock and not settings.has_api_key:
            console.print(KEY_HELP)
            raise typer.Exit(2)
        ok = _oneshot(console, agent, prompt)
        if session:
            session.close()
        raise typer.Exit(0 if ok else 1)

    banner(console, str(settings.workdir), settings.model if not mock else "mock", settings.has_api_key or mock)
    if not mock and not settings.has_api_key:
        print_hint(console, "尚未配置密钥。输入任务前请先设置 LINGSHU_API_KEY；或使用 lingshu --mock 演示。")
        console.print(KEY_HELP)

    while True:
        try:
            line = Prompt.ask(f"[prompt]{__brand__}>[/prompt]", console=console)
        except (KeyboardInterrupt, EOFError):
            console.print("\n[muted]再见。[/muted]")
            break
        text = (line or "").strip()
        if not text:
            continue
        if text in {"/exit", "/quit", ":q"}:
            console.print("[muted]再见。[/muted]")
            break
        if text == "/help":
            _print_help(console)
            continue
        if text == "/clear":
            agent.messages = agent.messages[:1]
            print_hint(console, "已清空对话（保留系统提示）。")
            continue
        if text == "/config":
            _print_config(console, settings, mock=mock)
            continue
        if text == "/tools":
            console.print("工具: " + ", ".join(agent.registry.names()))
            continue
        if not mock and not settings.has_api_key:
            console.print(KEY_HELP)
            continue
        _oneshot(console, agent, text)

    if session:
        session.close()


def _oneshot(console, agent: Agent, text: str) -> bool:
    try:
        result = agent.ask(
            text,
            on_text=lambda piece: console.print(piece, end=""),
            on_tool=lambda name, preview: print_tool(console, name, preview),
        )
    except LLMError as exc:
        print_error(console, str(exc))
        return False
    except KeyboardInterrupt:
        console.print("\n[warn]已中断。[/warn]")
        return False
    if result.text:
        console.print()
    else:
        print_hint(console, "模型没有返回正文。")
    return True


def _print_help(console) -> None:
    console.print(
        """
[brand]命令[/brand]
  /help     帮助
  /config   当前配置（密钥已脱敏）
  /tools    工具列表
  /clear    清空会话
  /exit     退出

一次性：  lingshu "修复 foo.py 的 bug"
演示：    lingshu --mock "写一个 hello"
"""
    )


def _print_config(console, settings: Settings, *, mock: bool) -> None:
    console.print(
        f"model={settings.model if not mock else 'mock'}\n"
        f"base_url={settings.base_url}\n"
        f"workdir={settings.workdir}\n"
        f"api_key={settings.masked_key()}\n"
        f"config={settings.config_path or '(默认)'}\n"
        f"confirm_shell={settings.confirm_shell}\n"
        f"save_sessions={settings.save_sessions}"
    )


@commands.command("serve")
def serve_cmd(
    workdir: Optional[Path] = typer.Option(None, "--workdir", "-w", help="项目工作目录"),
    model: Optional[str] = typer.Option(None, "--model", "-m", help="模型名"),
    host: str = typer.Option("0.0.0.0", "--host", help="监听地址"),
    port: int = typer.Option(17820, "--port", "-p", help="端口，默认 17820"),
    mock: bool = typer.Option(False, "--mock", help="使用脚本模型，方便没有密钥时联调 App"),
) -> None:
    """启动局域网同伴服务，供安卓「灵枢」App 远程下任务、看进度、批准命令。"""
    from lingshu.hub import LingshuHub
    from lingshu.serve import serve_forever

    settings = load_settings(workdir=workdir, model=model)
    hub = LingshuHub(settings, mock=mock)
    serve_forever(hub, host=host, port=port)


@commands.command("desktop")
def desktop_cmd(
    workdir: Optional[Path] = typer.Option(None, "--workdir", "-w", help="项目工作目录"),
    model: Optional[str] = typer.Option(None, "--model", "-m", help="模型名"),
    host: str = typer.Option("0.0.0.0", "--host", help="监听地址"),
    port: int = typer.Option(17820, "--port", "-p", help="端口，默认 17820"),
    mock: bool = typer.Option(False, "--mock", help="使用脚本模型，方便没有密钥时联调"),
    no_open: bool = typer.Option(False, "--no-open", help="只启动服务，不自动打开窗口"),
) -> None:
    """启动 Windows 电脑端图形界面（本地 Web UI + 同伴服务，可与手机共用会话）。"""
    from lingshu.desktop import run_desktop
    from lingshu.hub import LingshuHub

    settings = load_settings(workdir=workdir, model=model)
    hub = LingshuHub(settings, mock=mock)
    run_desktop(hub, host=host, port=port, open_ui=not no_open)


@commands.command("cloud")
def cloud_cmd(
    host: str = typer.Option("127.0.0.1", "--host", help="监听地址，公网部署请用反向代理 + HTTPS"),
    port: int = typer.Option(17800, "--port", "-p", help="端口，默认 17800"),
    data_dir: Path = typer.Option(Path.home() / ".lingshu" / "cloud", "--data-dir", help="数据库和工作目录所在位置"),
    mock: bool = typer.Option(False, "--mock", help="使用脚本模型，不需要真实模型接口"),
    no_sandbox: bool = typer.Option(
        False,
        "--no-sandbox",
        help="关闭 Docker 沙箱，命令直接在服务器上执行（仅限本机调试，严禁公网使用）",
    ),
) -> None:
    """启动云端服务：账号注册登录、用户自配模型 Key、在服务器上执行任务。"""
    import uvicorn

    from lingshu.accounts import AccountStore
    from lingshu.cloud import create_app

    console = make_console()
    secret_key = os.environ.get("LINGSHU_SECRET_KEY", "")
    if not secret_key:
        print_error(console, "需要设置环境变量 LINGSHU_SECRET_KEY（至少 32 字节）")
        raise typer.Exit(1)
    if len(secret_key.encode("utf-8")) < 32:
        print_error(console, "LINGSHU_SECRET_KEY 至少需要 32 字节")
        raise typer.Exit(1)
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "accounts.db"
    work_root = data_dir / "workdirs"
    work_root.mkdir(parents=True, exist_ok=True)
    accounts = AccountStore(db_path, secret_key.encode("utf-8"))
    app = create_app(accounts, root=work_root, mock=mock, sandbox=not no_sandbox)
    console.print(f"[info]灵枢云端服务已启动[/info]")
    console.print(f"  监听地址    {host}:{port}")
    console.print(f"  数据目录    {data_dir}")
    console.print(f"  沙箱        {'关闭' if no_sandbox else '开启（Docker）'}")
    console.print(f"  模式        {'mock' if mock else '生产'}")
    if not mock:
        console.print("需要用户在设置中配置自己的模型 API Key。")
    # 未开启 LINGSHU_TRUST_PROXY 时关闭 uvicorn 的 proxy_headers，
    # 避免默认信任本机 X-Forwarded-For 改写 request.client.host（BUG-49）。
    trust_proxy = os.environ.get("LINGSHU_TRUST_PROXY", "").strip() == "1"
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info",
        proxy_headers=trust_proxy,
    )


@commands.command("phone-link")
def phone_link_cmd(
    port: int = typer.Option(17820, "--port", "-p", help="要转发到手机的端口，需与 serve 一致"),
    interval: float = typer.Option(3.0, "--interval", help="重试 adb reverse 的间隔秒数"),
) -> None:
    """保持 adb reverse，让 USB 连接的手机通过 127.0.0.1 访问电脑上的 serve。"""
    from lingshu.phone_link import keep_reverse

    try:
        keep_reverse(port=port, interval=interval)
    except FileNotFoundError as exc:
        console = make_console()
        print_error(console, str(exc))
        raise typer.Exit(1)


if __name__ == "__main__":
    main()

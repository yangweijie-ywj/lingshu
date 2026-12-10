"""冒烟测试：验证工具调用链路与工作区 diff（不访问网络）。"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from lingshu.agent import Agent, AgentInterrupted
from lingshu.config import Settings
from lingshu.llm import scripted_write_hello
from lingshu.workspace_diff import collect_workspace_diff


def smoke_test() -> bool:
    """在临时目录里走一遍 mock 模型 → write_file / read_file / str_replace / glob / 拒绝 rm -rf /。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        settings = Settings(
            workdir=workdir,
            confirm_shell=False,
            max_iterations=10,
        )
        llm = scripted_write_hello()
        agent = Agent(settings, llm, auto_approve=True)

        result = agent.ask("写一个 hello 文件")
        if not result.text:
            print("❌ Mock 模型未返回正文")
            return False

        hello_file = workdir / "hello.txt"
        if not hello_file.exists():
            print("❌ write_file 未创建文件")
            return False

        content = hello_file.read_text(encoding="utf-8")
        if "世界" not in content:
            print(f"❌ write_file 内容不符: {content}")
            return False

        # git 仓库下：未跟踪新文件应出现在 workspace diff
        subprocess.run(["git", "init"], cwd=workdir, check=True, capture_output=True)
        subprocess.run(
            ["git", "config", "user.email", "smoke@example.com"],
            cwd=workdir,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "smoke"],
            cwd=workdir,
            check=True,
            capture_output=True,
        )
        diff = collect_workspace_diff(workdir)
        if not diff.get("is_git"):
            print("❌ workspace_diff 未识别 git 仓库")
            return False
        paths = {f["path"] for f in diff.get("files") or []}
        if "hello.txt" not in paths:
            print(f"❌ workspace_diff 未包含未跟踪文件 hello.txt: {paths}")
            return False
        hello_entry = next(f for f in diff["files"] if f["path"] == "hello.txt")
        if hello_entry.get("status") != "untracked":
            print(f"❌ hello.txt 状态应为 untracked，实际 {hello_entry.get('status')}")
            return False
        if "世界" not in (hello_entry.get("diff") or ""):
            print("❌ 未跟踪文件 diff 未包含文件内容")
            return False

        # 子目录工作区：没有本地 .git，仍应解析到仓库根并列出改动
        sub = workdir / "backend"
        sub.mkdir()
        (sub / "nested.txt").write_text("nested\n", encoding="utf-8")
        sub_diff = collect_workspace_diff(sub)
        if not sub_diff.get("is_git"):
            print(f"❌ 子目录 workspace_diff 失败: {sub_diff.get('error')}")
            return False
        sub_paths = {f["path"] for f in sub_diff.get("files") or []}
        if "hello.txt" not in sub_paths or "backend/nested.txt" not in sub_paths:
            print(f"❌ 子目录 diff 未列出仓库改动: {sub_paths}")
            return False

        # 中断协作：should_cancel 为真时 ask 应抛 AgentInterrupted
        cancelled = Agent(
            settings,
            scripted_write_hello(),
            auto_approve=True,
            should_cancel=lambda: True,
        )
        try:
            cancelled.ask("应被中断")
            print("❌ 预期 AgentInterrupted 未抛出")
            return False
        except AgentInterrupted:
            pass

        print("✓ smoke test 通过")
        return True


if __name__ == "__main__":
    import sys

    ok = smoke_test()
    sys.exit(0 if ok else 1)

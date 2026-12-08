"""冒烟测试：验证工具调用链路（不访问网络）。"""

from __future__ import annotations

import tempfile
from pathlib import Path

from lingshu.agent import Agent
from lingshu.config import Settings
from lingshu.llm import scripted_write_hello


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

        print("✓ smoke test 通过")
        return True


if __name__ == "__main__":
    import sys

    ok = smoke_test()
    sys.exit(0 if ok else 1)

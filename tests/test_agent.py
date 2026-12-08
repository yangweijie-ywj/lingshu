"""测试 Agent 循环。"""

import tempfile
from pathlib import Path

from lingshu.agent import Agent
from lingshu.config import Settings
from lingshu.llm import scripted_write_hello


def test_agent_mock_loop():
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        settings = Settings(workdir=workdir, max_iterations=5)
        llm = scripted_write_hello()
        agent = Agent(settings, llm, auto_approve=True)

        result = agent.ask("写一个 hello")
        assert result.text
        assert result.steps <= 2
        assert len(result.tool_trace) > 0

        hello_file = workdir / "hello.txt"
        assert hello_file.exists()
        content = hello_file.read_text(encoding="utf-8")
        assert "世界" in content

"""测试工具基础设施。"""

import json
import tempfile
from pathlib import Path

from lingshu.tools.base import ToolContext, safe_path
from lingshu.tools import build_registry


def test_safe_path_in_workdir():
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        ctx = ToolContext(workdir=workdir)

        allowed = safe_path(ctx, "foo.txt")
        assert allowed == workdir / "foo.txt"

        allowed = safe_path(ctx, "sub/bar.py")
        assert allowed == workdir / "sub" / "bar.py"


def test_safe_path_reject_escape():
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        ctx = ToolContext(workdir=workdir)

        try:
            safe_path(ctx, "../etc/passwd")
            assert False, "应拒绝越界路径"
        except ValueError as exc:
            assert "越出工作目录" in str(exc)


def test_read_write_file():
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        ctx = ToolContext(workdir=workdir)
        registry = build_registry()

        write_result = registry.execute(ctx, "write_file", {"path": "test.txt", "content": "hello\nworld\n"})
        write_data = json.loads(write_result)
        assert write_data["ok"] is True

        read_result = registry.execute(ctx, "read_file", {"path": "test.txt"})
        read_data = json.loads(read_result)
        assert read_data["ok"] is True
        assert "hello" in read_data["content"]


def test_str_replace():
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        ctx = ToolContext(workdir=workdir)
        registry = build_registry()

        file_path = workdir / "test.py"
        file_path.write_text("def foo():\n    pass\n", encoding="utf-8")

        result = registry.execute(
            ctx,
            "str_replace",
            {
                "path": "test.py",
                "old_string": "    pass",
                "new_string": "    return 42",
            },
        )
        data = json.loads(result)
        assert data["ok"] is True

        updated = file_path.read_text(encoding="utf-8")
        assert "return 42" in updated


def test_glob():
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir)
        ctx = ToolContext(workdir=workdir)
        registry = build_registry()

        (workdir / "a.py").write_text("", encoding="utf-8")
        (workdir / "b.txt").write_text("", encoding="utf-8")

        result = registry.execute(ctx, "glob", {"pattern": "*.py"})
        data = json.loads(result)
        assert data["ok"] is True
        assert "a.py" in data["files"]
        assert "b.txt" not in data["files"]


def test_grep_skips_symlink_outside_workdir():
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir) / "work"
        outside = Path(tmpdir) / "outside"
        workdir.mkdir()
        outside.mkdir()
        secret = outside / "secret.txt"
        secret.write_text("leak-token-abc\n", encoding="utf-8")
        link = workdir / "link_out"
        link.symlink_to(outside)

        ctx = ToolContext(workdir=workdir)
        registry = build_registry()
        result = registry.execute(ctx, "grep", {"pattern": "leak-token", "path": "."})
        data = json.loads(result)
        assert data["ok"] is True
        assert data["total"] == 0


def test_glob_skips_symlink_outside_workdir():
    with tempfile.TemporaryDirectory() as tmpdir:
        workdir = Path(tmpdir) / "work"
        outside = Path(tmpdir) / "outside"
        workdir.mkdir()
        outside.mkdir()
        (outside / "ext.py").write_text("", encoding="utf-8")
        (workdir / "ok.py").write_text("", encoding="utf-8")
        (workdir / "ext_link").symlink_to(outside)

        ctx = ToolContext(workdir=workdir)
        registry = build_registry()
        result = registry.execute(ctx, "glob", {"pattern": "**/*"})
        data = json.loads(result)
        assert data["ok"] is True
        assert "ok.py" in data["files"]
        assert "ext_link" not in data["files"]
        assert "ext_link" not in data["directories"]
        assert not any("ext.py" in f for f in data["files"])

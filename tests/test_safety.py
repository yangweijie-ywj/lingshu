"""测试 shell 安全策略。"""

from lingshu.safety import inspect_shell


def test_deny_dangerous():
    result = inspect_shell("rm -rf /")
    assert not result.allowed
    assert "拒绝" in result.reason

    result = inspect_shell("format C:")
    assert not result.allowed

    result = inspect_shell("mkfs.ext4 /dev/sda")
    assert not result.allowed


def test_confirm_destructive():
    result = inspect_shell("rm foo.txt")
    assert result.allowed
    assert result.needs_confirm

    result = inspect_shell("git reset --hard")
    assert result.allowed
    assert result.needs_confirm


def test_allow_safe():
    result = inspect_shell("ls -la")
    assert result.allowed
    assert not result.needs_confirm

    result = inspect_shell("python -m pytest")
    assert result.allowed
    assert not result.needs_confirm

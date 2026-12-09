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


def test_deny_root_rm_variants():
    for cmd in [
        "rm -r -f /",
        "rm -f -r /",
        "rm --recursive --force /",
        "rm --force --recursive /",
        "rm -rf /*",
        "rm -r -f '/'",
        'rm -r -f "/"',
    ]:
        result = inspect_shell(cmd)
        assert not result.allowed, cmd
        assert "拒绝" in result.reason


def test_confirm_destructive():
    result = inspect_shell("rm foo.txt")
    assert result.allowed
    assert result.needs_confirm

    result = inspect_shell("git reset --hard")
    assert result.allowed
    assert result.needs_confirm


def test_confirm_equivalent_delete_clear():
    cases = [
        "find . -name '*.tmp' -delete",
        "python -c 'import shutil; shutil.rmtree(\"build\")'",
        "python3 -c \"import shutil; shutil.rmtree('out')\"",
        "> secrets.txt",
        "echo > wiped.log",
        "truncate -s 0 data.bin",
        "git restore --staged file.py",
        "git restore file.py",
        "dd if=/dev/zero of=out.bin",
        "cp /dev/null wiped.txt",
        "echo a | tee target.txt",
        'node -e "require(\'fs\').rmSync(\'x\')"',
        "mv notes.txt /tmp/",
    ]
    for cmd in cases:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert result.needs_confirm, cmd


def test_allow_safe():
    result = inspect_shell("ls -la")
    assert result.allowed
    assert not result.needs_confirm

    result = inspect_shell("python -m pytest")
    assert result.allowed
    assert not result.needs_confirm

    result = inspect_shell("find . -name '*.py'")
    assert result.allowed
    assert not result.needs_confirm

    result = inspect_shell("cat README.md")
    assert result.allowed
    assert not result.needs_confirm

    result = inspect_shell("echo hello >/dev/null")
    assert result.allowed
    assert not result.needs_confirm

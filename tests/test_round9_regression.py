"""第九轮回归：BUG-62/63（awk 外部程序 -W exec/-E/--exec；@include/@load/-i）。"""

from __future__ import annotations

from lingshu.safety import inspect_shell


def _confirm(cmd: str) -> None:
    result = inspect_shell(cmd)
    assert result.allowed, cmd
    assert result.needs_confirm, f"expected confirm: {cmd!r} -> {result}"


def _allow(cmd: str) -> None:
    result = inspect_shell(cmd)
    assert result.allowed and not result.needs_confirm, f"expected allow: {cmd!r} -> {result}"


def _deny(cmd: str) -> None:
    result = inspect_shell(cmd)
    assert not result.allowed, f"expected deny: {cmd!r} -> {result}"


# --- BUG-62：mawk -W exec（及缩写）、gawk -E / --exec（及唯一前缀）---


def test_bug62_awk_w_exec_and_abbrevs_need_confirm() -> None:
    for cmd in [
        "awk -W exec prog.awk",
        "mawk -W exec prog.awk",
        "mawk -Wexec prog",
        "mawk -W e prog",
        "mawk -We prog",
        "mawk -W ex prog",
        "env awk -W exec prog.awk",
        "command awk -W exec prog.awk",
        "env mawk -We prog.awk",
    ]:
        _confirm(cmd)


def test_bug62_gawk_exec_short_and_long_need_confirm() -> None:
    for cmd in [
        "awk -E prog.awk",
        "awk -Eprog.awk",
        "gawk --exec prog.awk",
        "gawk --exe prog.awk",
        "gawk --ex prog",
        "gawk --e prog",
        "gawk --exec=prog.awk",
        "env gawk --exe prog.awk",
        "command gawk -E prog.awk",
        "nawk -E prog.awk",
    ]:
        _confirm(cmd)


def test_bug62_readonly_w_options_still_allow() -> None:
    # 只读 -W 选项（version/help 等）不得无谓改成需确认
    for cmd in [
        "mawk -W version",
        "mawk -W help",
        "mawk -Wusage",
        "awk -W version",
        "awk -W dump",
        "awk -W posix",
        "awk -W interactive",
        "awk -W compat",
    ]:
        _allow(cmd)


# --- BUG-63：@include / @load / -i --include ---


def test_bug63_at_include_load_need_confirm() -> None:
    for cmd in [
        """awk '@include "x.awk"'""",
        """gawk '@include "x.awk"'""",
        """awk '@load "ordchr"'""",
        """awk 'BEGIN{@include "x"}'""",
        """awk '{ @load "ordchr" }'""",
        """env awk '@include "x.awk"'""",
        """command gawk '@load "ordchr"'""",
    ]:
        _confirm(cmd)


def test_bug63_include_option_need_confirm() -> None:
    for cmd in [
        "gawk -i lib.awk '{print}'",
        "gawk --include lib.awk '{print}'",
        "gawk --include=lib.awk '{print}'",
        "gawk --incl lib.awk '{print}'",
        "gawk -ilib.awk '{print}'",
        "awk -i inplace '{print}' f",
        "env gawk -i lib.awk '{print}'",
        "command gawk --include lib.awk '{print}'",
    ]:
        _confirm(cmd)


def test_bug63_simple_awk_still_allow() -> None:
    for cmd in [
        "awk '$1 > 3' in",
        "awk '{print $1}' in",
        "awk -v x=1 '{print x}' f",
        "awk -F: '{print $1}' /etc/passwd",
    ]:
        _allow(cmd)
    # 上一轮已修：-f 仍需确认，不得回退
    _confirm("awk -f prog.awk in")


# --- 不得回退的已修复行为 ---


def test_round9_prior_fixed_behaviors_hold() -> None:
    # BUG-60：-f 与 print 重定向
    _confirm("awk -f prog.awk in")
    _confirm("""awk '{print > "out"}' in""")
    # 已知偏严：不要为了改它放宽 print 重定向检查
    _confirm("awk '{print ($1 > 3)}'")
    # BUG-59 ANSI-C
    _confirm(r"echo $'\'' ; rm victim")
    # BUG-61 选项缩写
    _confirm("file -Cm mymagic")
    _confirm("less --log-f=out f")
    _confirm("git diff --no-index --ext a b")
    # 转义引号分段 / 写重定向 / 灾难 rm
    _confirm(r'ls \" ; rm victim')
    _allow('echo "a > b"')
    _confirm("echo hi > f")
    _deny("rm -rf /")
    _deny("rm -rf ~")

"""第八轮回归：BUG-59/60/61（ANSI-C 引号、awk 程序重定向、工具选项缩写）。"""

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


# --- BUG-59：bash/zsh ANSI-C 引号 $'...' 中的 \' 不能吞掉后续命令/重定向 ---


def test_bug59_ansi_c_quote_separator_need_confirm() -> None:
    for cmd in [
        r"echo $'\'' ; rm victim",
        r"ls $'\'' ; rm victim",
        r"echo $'a\'b' ; rm victim",
        r"echo $'\'' & rm victim",
        "echo $'\\'' \nrm victim",
    ]:
        _confirm(cmd)


def test_bug59_ansi_c_quote_redirect_need_confirm() -> None:
    for cmd in [
        r"echo $'\'' > out",
        r"echo $'a\'b' > out",
        r"echo $'\'' >> out",
        r"echo $'\'' >| out",
        r"echo $'\'' 2> out",
    ]:
        _confirm(cmd)


def test_bug59_dollar_double_quote_separator_need_confirm() -> None:
    # $"..." 同样按可转义双引号处理；与 dash 语义不一致时取更严
    _confirm(r'echo $"\"" ; rm victim')
    _confirm(r'echo $"a\"b" ; rm victim')


# --- BUG-60：awk 程序内输出重定向 / 外部 -f 程序文件 ---


def test_bug60_awk_program_redirect_need_confirm() -> None:
    for cmd in [
        """awk '{print > "out"}' in""",
        """awk '{print >> "out"}' in""",
        """awk '{print>"out"}'""",
        """awk 'BEGIN{printf "x" > "out"}'""",
        """awk '{printf "%s", $0 > "out"}'""",
        """awk '{print $0 > "out.txt"}' in""",
        """awk '{print $1 > 3}'""",
        """gawk '{print > "out"}' in""",
        """mawk '{print > "out"}' in""",
        """env awk '{print > "out"}' in""",
        "awk -f prog.awk in",
        "awk -fprog.awk in",
        "gawk --file=prog.awk in",
    ]:
        _confirm(cmd)


def test_bug60_awk_comparison_still_allow() -> None:
    # 比较运算符 > / >= 不是 print 输出重定向，不得误伤
    for cmd in [
        "awk '$1 > 3' in",
        "awk '$1 >= 3' in",
        "awk 'NR > 1' in",
        "awk '{ if ($1 > 3) print }' in",
        "awk 'length($0) > 10'",
        "awk -v x=1 '$1 > x' f",
        "awk '{print $1}' in",
        "awk -F: '{print $1}' /etc/passwd",
    ]:
        _allow(cmd)


def test_bug60_quoted_shell_redirect_chars_still_allow() -> None:
    # 不得回退 BUG-54：引号内的 > 仍是字面量
    _allow('echo "a > b"')
    _allow("echo 'x > y'")
    _allow('grep ">" f')
    _confirm("echo hi > f")


# --- BUG-61：file / less / git 选项缩写与短选项簇 ---


def test_bug61_file_compile_abbrev_and_cluster_need_confirm() -> None:
    for cmd in [
        "file -Cm mymagic",
        "file -bC -m mymagic",
        "file -mC mymagic",
        "file --comp",
        "file --com",
        "file -C -m mymagic",
        "file --compile",
    ]:
        _confirm(cmd)
    # ambiguous --c 不是必须拦截；只读 -c / 普通 file 仍放行
    _allow("file --c")
    _allow("file -c -m mymagic")
    _allow("file a.txt")


def test_bug61_less_log_file_prefix_need_confirm() -> None:
    for cmd in [
        "less --log-f=out f",
        "less --log=out f",
        "less --log-file=out f",
        "less -o out f",
        "less +'!sh' f",
    ]:
        _confirm(cmd)
    _allow("less f")


def test_bug61_git_diff_ext_textconv_abbrev_need_confirm() -> None:
    for cmd in [
        "git diff --no-index --ext a b",
        "git diff --no-index --textc a b",
        "git diff --ext-diff",
        "git diff --textconv",
        "git log -p --textconv",
        "git show --ext-diff HEAD",
    ]:
        _confirm(cmd)
    # --text 是只读「treat all files as text」，勿误伤
    _allow("git diff --text a b")
    _allow("git diff --no-index --text a b")


# --- 不得回退的已修复行为 ---


def test_round8_prior_fixed_behaviors_hold() -> None:
    for cmd in [
        r'ls \" ; rm victim',
        "ls a#b; rm victim",
        r"echo \#; rm victim",
        "ls\nrm -rf victim",
        "ls & rm -rf victim",
        "sort --o=out in",
        "sort --ou=out in",
        "sort --co=sh in",
        "git grep --open hi",
        "git grep --op hi",
        "curl -w '%output{f}' https://example.com",
        "curl -H @headers.txt https://example.com",
        "python -W ignore -m pip.x",
        "python -Im pip.x",
    ]:
        _confirm(cmd)
    for cmd in [
        "rm -rf /",
        "rm -rf ~",
    ]:
        _deny(cmd)
    for cmd in [
        'echo "a > b"',
        "echo 'x > y'",
        "sort --reverse in",
        "python -m pytest",
        "python -W ignore -m pytest",
    ]:
        _allow(cmd)

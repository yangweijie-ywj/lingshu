"""第七轮回归：BUG-54/55/56/57/58（分段转义、curl/工具写选项、python -m、引号内重定向）。"""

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


# --- BUG-55：反斜杠转义引号 / 词中或转义的 # 不能吞掉后续命令 ---


def test_bug55_escaped_quotes_and_hash_split_need_confirm() -> None:
    for cmd in [
        'ls \\" ; rm victim',
        "ls \\' ; rm victim",
        'ls \\"; rm victim',
        'echo \\" & rm victim',
        "ls a#b; rm victim",
        "echo \\#; rm victim",
        "echo 'a'#b; rm victim",
        "ls ${x#y}; rm victim",
        "ls $#; rm victim",
        'echo "a"#b; rm victim',
        "ls a\\ #b; rm victim",
        "echo x#; rm victim",
        'ls \\" \n rm victim',
        "ls a#b & rm victim",
    ]:
        _confirm(cmd)


def test_bug55_previous_separators_still_confirm_or_deny() -> None:
    for cmd in [
        "ls\nrm -rf victim",
        "ls & rm -rf victim",
        "ls # comment\nrm victim",
        "echo A\r\nrm victim",
        "ls &\nrm victim",
        "git status\ngit reset --hard",
    ]:
        _confirm(cmd)
    for cmd in [
        "echo hi\nrm -rf /",
        "rm -rf /",
        "rm -rf ~",
        r"r\m -r -f /",
    ]:
        _deny(cmd)


def test_bug55_quoted_literals_still_allow() -> None:
    _allow('echo "a\nb"')
    _allow('echo "a & b"')
    _allow('echo "a;b"')
    _allow('echo "x | y"')
    _allow("echo A\r\necho B")


# --- BUG-54：引号内 > < 不再误伤；未加引号重定向仍需确认 ---


def test_bug54_quoted_redirect_chars_allow() -> None:
    for cmd in [
        'echo "a > b"',
        "echo 'x > y'",
        'grep ">" f',
        'grep -n "<div" f.html',
        'rg "a>b" .',
        'git commit -m "fix: a > b"',
        'git log --format="%h > %s"',
        'printf "%s" "a>b"',
    ]:
        _allow(cmd)


def test_bug54_unquoted_redirect_still_confirm() -> None:
    _confirm("echo hi > f")
    _confirm("echo hi >> f")
    _confirm("cat < f")


# --- BUG-56：curl -w %output / -H @file ---


def test_bug56_curl_writeout_and_header_file_need_confirm() -> None:
    for cmd in [
        "curl -w '%output{f}' https://example.com",
        "curl -w%output{f}x https://example.com",
        "curl -Sw '%output{out.txt}' https://example.com",
        "curl -H @headers.txt https://example.com",
        "curl --header @headers.txt https://example.com",
        "curl -w @fmt.txt https://example.com",
        "curl --write-out '%output{f}' https://example.com",
    ]:
        _confirm(cmd)


def test_bug56_readonly_curl_wget_still_allow() -> None:
    for cmd in [
        "curl https://example.com",
        "curl -I https://example.com",
        "curl -s https://example.com",
        "curl -sI https://example.com",
        "wget -O- https://example.com",
        "wget -O - https://example.com",
    ]:
        _allow(cmd)
    _confirm("wget https://example.com")


# --- BUG-57：其他白名单命令写文件/执行选项 ---


def test_bug57_tool_write_exec_options_need_confirm() -> None:
    for cmd in [
        "sort --out=o in",
        "sort --outp=o in",
        "sort --compress-prog=sh in",
        # GNU 唯一前缀缩写（本机 sort/git 实测接受）
        "sort --o=out in",
        "sort --ou=out in",
        "sort --co=sh in",
        "sort --comp=sh in",
        "git grep -nO x",
        "git grep -nOsh x",
        "git grep -inO x",
        "git grep --open hi",
        "git grep --op hi",
        "git config edit",
        "git diff --ext-diff",
        "git diff --textconv",
        "git log -p --textconv",
        "awk -l inplace",
        "awk --load inplace",
        "less -o out f",
        "less -O out f",
        "less --log-file=out f",
        "rg --pre sh pattern",
        "rg --pre=sh pattern",
        "rg --hostname-bin sh",
        "file -C -m mymagic",
        "file --compile",
        "tree -o out",
        "http name=@file.txt https://example.com",
        "http POST https://example.com file@data.bin",
        "httpx --data @f https://example.com",
    ]:
        _confirm(cmd)


def test_bug57_normal_readonly_tools_still_allow() -> None:
    for cmd in [
        "sort a.txt",
        "sort --reverse in",
        "sort --numeric-sort in",
        "sort --check in",
        "uniq a.txt",
        "git status",
        "git log -1",
        "git diff",
        "git grep --only-matching hi",
        "git grep --or -e a -e b",
        "rg pattern .",
        "file a.txt",
        "tree .",
        "less f",
        "http https://example.com",
        "httpx https://example.com",
    ]:
        _allow(cmd)


# --- BUG-58：python -m 前带参选项 / -Im 粘连 ---


def test_bug58_python_module_with_interpreter_options() -> None:
    for cmd in [
        "python -W ignore -m pip.x",
        "python -X dev -m pip.x",
        "python --check-hash-based-pycs always -m pip.x",
        "python -Im pip.x",
        "python3 -Wignore -m pip.evil",
        "python -Bm http.server.x",
    ]:
        _confirm(cmd)
    _allow("python -m pytest")
    _allow("python -m pip")
    _allow("python -W ignore -m pytest")
    _allow("python -Im json.tool")
    _allow("python script.py")


# --- 抽查：正常开发命令与既有收紧未改坏 ---


def test_round7_normal_dev_commands_and_prior_holds() -> None:
    for cmd in [
        "ls",
        "git status",
        "git log",
        "git diff",
        "pytest",
        "npm install",
        "npm test",
        "npm run build",
        "cargo build",
        "python script.py",
        "sort in.txt",
        "uniq in.txt",
        "cp a b",
        "touch f",
    ]:
        _allow(cmd)
    for cmd in [
        "sed 's/foo/bar/' f",
        "make",
        "make test",
        "mvn test",
        "gradle clean",
    ]:
        _confirm(cmd)

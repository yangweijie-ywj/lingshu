"""第六轮回归：BUG-50/51/52/53（shell 分段、写文件选项、python -m 精确匹配）。"""

from __future__ import annotations

from lingshu.safety import inspect_shell


def _confirm(cmd: str) -> None:
    result = inspect_shell(cmd)
    assert result.allowed, cmd
    assert result.needs_confirm, f"expected confirm: {cmd}"


def _allow(cmd: str) -> None:
    result = inspect_shell(cmd)
    assert result.allowed and not result.needs_confirm, cmd


def _deny(cmd: str) -> None:
    result = inspect_shell(cmd)
    assert not result.allowed, cmd


# --- BUG-50：换行 / \\r\\n / 单个 & / 注释后换行 需分段检查 ---


def test_bug50_newline_and_ampersand_split_need_confirm() -> None:
    for cmd in [
        "ls\nrm -rf victim",
        "ls & rm -rf victim",
        "ls &\nrm victim",
        "echo hi\nrm -rf victim",
        "git status\ngit reset --hard",
        "ls # comment\nrm victim",
        "echo A\r\nrm victim",
    ]:
        _confirm(cmd)


def test_bug50_crlf_safe_segments_still_allow() -> None:
    # 两段都安全时应放行（验证 \\r\\n 被当作分隔而非吞掉）
    _allow("echo A\r\necho B")


def test_bug50_existing_separators_and_deny_hold() -> None:
    for cmd in [
        "ls && rm victim",
        "ls;rm victim",
        "ls | rm victim",
    ]:
        _confirm(cmd)
    _deny("echo hi\nrm -rf /")


def test_bug50_quoted_newline_and_ampersand_still_allow() -> None:
    _allow('echo "a\nb"')
    _allow('echo "a & b"')


def test_bug50_redirect_ampersand_not_split() -> None:
    # 2>&1 / &> / >& 中的 & 不应被当成命令分隔；重定向本身仍按既有策略处理
    for cmd in [
        "ls 2>&1",
        "echo hi >& out",
        "echo hi &> out",
    ]:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        # 非 /dev/null 重定向需确认（既有行为）；关键是不要拆成两段后误放行
        assert result.needs_confirm, cmd


# --- BUG-51/52：curl/wget/http/httpx 与其它写文件选项需确认 ---


def test_bug51_curl_write_and_unknown_need_confirm() -> None:
    for cmd in [
        "curl --libcurl out.c https://example.com",
        "curl --etag-save etag.txt https://example.com",
        "curl --alt-svc alt.txt https://example.com",
        "curl --hsts hsts.txt https://example.com",
        "curl -T file https://example.com",
        "curl --upload-file file https://example.com",
        "curl -d @file https://example.com",
        "curl --data @file https://example.com",
        "curl --data-binary @file https://example.com",
        "curl --data-raw @file https://example.com",
        "curl -F file=@file https://example.com",
        "curl --form file=@file https://example.com",
        "curl --json @file https://example.com",
        # 第五轮已覆盖的写文件选项仍需确认
        "curl -o f http://example.com/",
        "curl --output f http://example.com/",
        "curl -O http://example.com/a.txt",
        "curl -c cookies.txt http://example.com/",
        "curl -K cfg http://example.com/",
    ]:
        _confirm(cmd)


def test_bug51_wget_stdout_with_write_options_need_confirm() -> None:
    for cmd in [
        "wget -O- -e output_document=file https://example.com",
        "wget -O- --execute=output_document=file https://example.com",
        "wget -O- --warc-file=w.warc https://example.com",
        "wget -O- --hsts-file=hsts https://example.com",
        "wget -O- --post-file=f https://example.com",
        "wget -O- --body-file=f https://example.com",
        "wget -O- --config=c https://example.com",
        "wget -O- -r https://example.com",
        "wget -O- --recursive https://example.com",
        "wget -O- -m https://example.com",
        "wget -O- --mirror https://example.com",
    ]:
        _confirm(cmd)


def test_bug52_http_httpx_sort_uniq_find_git_awk_need_confirm() -> None:
    for cmd in [
        "http --download https://example.com",
        "http -d https://example.com",
        "http -o out https://example.com",
        "http --output out https://example.com",
        "http --session s https://example.com",
        "httpx -o out https://example.com",
        "httpx --output out https://example.com",
        "httpx --save-as out https://example.com",
        "sort -o out.txt a.txt",
        "sort --output=out a.txt",
        "sort --compress-program=gzip a.txt",
        "uniq a.txt b.txt",
        "find . -fprint out.txt",
        'find . -fprintf out "%p\\n"',
        "find . -fls out",
        "find . -fprint0 out",
        r"find . -ok rm {} \;",
        r"find . -okdir rm {} \;",
        "git diff --output=out",
        "git log --output out",
        "git show --output=out HEAD",
        "git config alias.x status",
        "git config pager.log less",
        "git config core.fsmonitor true",
        "git config core.sshCommand evil",
        "git config --unset user.name",
        "git grep -O pattern",
        'awk -i inplace "{print}" f',
    ]:
        _confirm(cmd)


def test_bug51_52_readonly_http_tools_still_allow() -> None:
    for cmd in [
        "curl https://example.com",
        "curl -sI https://example.com",
        "wget -O- https://example.com",
        "wget -q -O - https://example.com",
        "wget --output-document=- https://example.com",
        "http https://example.com",
        "httpx https://example.com",
        "sort a.txt",
        "uniq a.txt",
        "find . -name '*.py'",
        "git diff",
        "git log -1",
        "git config --get user.name",
        "git config --list",
        "git config user.name",
        'awk "{print}" f',
    ]:
        _allow(cmd)


# --- BUG-53：python -m 只精确匹配白名单模块 ---


def test_bug53_python_module_exact_match() -> None:
    _confirm("python -m pip.x")
    _confirm("python -m http.server.x")
    _confirm("python3 -m pip.evil")
    _allow("python -m pytest")
    _allow("python -m pip")
    _allow("python -m http.server")


# --- 抽查：此前策略未改坏 ---


def test_round6_previous_safety_holds() -> None:
    for cmd in [
        "rm foo.txt",
        "env -S 'rm -rf sub'",
        "$(echo cm0= | base64 -d) -rf victim",
        "bash script.sh",
        "sed 's/foo/bar/' f",
        "sed -f script.sed f",
        "make test",
        "gmake all",
        "mvn test",
        "gradle clean",
        "wget https://example.com",
        "wget --spider https://example.com",
    ]:
        _confirm(cmd)
    for cmd in [
        "rm -rf /",
        "env -S 'rm -rf /'",
        r"r\m -rf /",
    ]:
        _deny(cmd)
    for cmd in [
        "pytest",
        "git commit -m 'msg'",
        "npm install",
        "python script.py",
        "ls",
        "curl https://example.com",
        "wget -O-",
    ]:
        _allow(cmd)

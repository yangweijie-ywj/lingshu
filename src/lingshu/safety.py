"""Shell 安全策略：拒绝清单 + 安全白名单；其余默认需确认。

黑名单无法穷尽命令替换 / 解释器删除等绕过；因此对非白名单命令默认要求确认。
白名单覆盖常见只读与正常开发命令，避免误伤。
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass


_DENY = [
    # rm -rf / 及短选项组合（含引号包裹的 /、~、$HOME）
    re.compile(r"rm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+(/|\*|$|~|\$HOME|\$\{HOME\})", re.I),
    re.compile(r"rm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*f[a-zA-Z]*r[a-zA-Z]*\s+(/|\*|$|~|\$HOME|\$\{HOME\})", re.I),
    re.compile(r"rm\s+-rf\s+(/|\*|$|~|\$HOME|\$\{HOME\})", re.I),
    re.compile(r"rm\s+-rf\s+/\*", re.I),
    # 拆开写法和长选项：rm -r -f /、rm --recursive --force /
    re.compile(r"rm\s+(-[rf]+\s+)+(/|\*|/\*|~|\$HOME|\$\{HOME\})", re.I),
    re.compile(
        r"rm\s+(?:(?:-[rf]+|--recursive|--force|--no-preserve-root)\s+)+(/|\*|/\*|~|\$HOME|\$\{HOME\})",
        re.I,
    ),
    re.compile(r"rm\s+--no-preserve-root", re.I),
    # 递归删除根或家目录的其它写法
    re.compile(
        r"rm\s+(?:(?:-\w+|--[\w-]+)\s+)*(?:/|~|\$HOME|\$\{HOME\})(?:\s|$)",
        re.I,
    ),
    re.compile(r"mkfs(\.\w+)?\b", re.I),
    re.compile(r"\bformat\s+[a-z]:", re.I),
    re.compile(r"\bdd\s+.*\bof\s*=\s*/dev/", re.I),
    re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*;\s*\}", re.I),
    re.compile(r"\b(shutdown|reboot|halt|poweroff)\b", re.I),
    re.compile(r"\bdiskpart\b", re.I),
    re.compile(r"remove-item\s+.*(-recurse|-r)\b.*(\s|^)(c:\\|/)\s*$", re.I),
    re.compile(r"remove-item\s+.*\s+-path\s+['\"]?(c:\\|/|/)['\"]?", re.I),
    re.compile(r"del\s+/[sf]\s+[a-z]:\\?\s*$", re.I),
    re.compile(r"del\s+/[sfq ]+\s*[a-z]:\\", re.I),
    re.compile(r"rd\s+/s\s+.\\s*$", re.I),
    re.compile(r"rd\s+/s\s+/q\s+[a-z]:\\", re.I),
    re.compile(r"cipher\s+/w:", re.I),
    re.compile(r"reg\s+delete\s+hk(lm|cu|cr)\\", re.I),
    re.compile(r"\bsudo\s+rm\b", re.I),
    re.compile(r">\s*/dev/sd[a-z]", re.I),
    re.compile(r"\bcurl\b.+\|\s*(ba)?sh\b", re.I),
    re.compile(r"\bwget\b.+\|\s*(ba)?sh\b", re.I),
    re.compile(r"invoke-expression\s*\(.*download", re.I),
    re.compile(r"iex\s*\(.*downloadstring", re.I),
]

# 命令替换 / 进程替换：无法静态确认最终执行内容
_CMD_SUBST = re.compile(r"\$\(|`|<\(")
_EVAL_WORD = re.compile(r"(^|[\s;|&])eval\b", re.I)
_BENIGN_REDIRECT = re.compile(
    r"(?:(?:\d)?>>?\s*/dev/null|&>\s*/dev/null|2>>?\s*/dev/null)",
    re.I,
)
_REDIRECT_LEFT = re.compile(r">>?|>\||<\s*[^=]")

# 常见只读 / 信息类工具（单段命令的首词）
_SAFE_BINARIES = {
    "ls",
    "dir",
    "cat",
    "head",
    "tail",
    "pwd",
    "whoami",
    "date",
    "which",
    "type",
    "file",
    "wc",
    "du",
    "df",
    "id",
    "uname",
    "hostname",
    "printenv",
    "echo",
    "printf",
    "true",
    "false",
    "basename",
    "dirname",
    "realpath",
    "readlink",
    "md5sum",
    "sha256sum",
    "sha1sum",
    "sort",
    "uniq",
    "cut",
    "tr",
    "grep",
    "egrep",
    "fgrep",
    "rg",
    "find",
    "tree",
    "less",
    "more",
    "clear",
    "sleep",
    "stat",
    "diff",
    "cmp",
    "comm",
    "column",
    "nl",
    "od",
    "hexdump",
    "strings",
    "jq",
    "base64",
    "seq",
    "cal",
    "uptime",
    "free",
    "ps",
    "top",
    "curl",
    "wget",
    "http",
    "httpx",
    # 非破坏性写入（开发常用）
    "cp",
    "mkdir",
    "touch",
}

# env 会吃掉选项 / NAME=VALUE 后执行真实命令，必须剥开再检查
# 注意：-S / --split-string 单独处理（字符串本身就是待执行命令行）
_ENV_OPT_WITH_ARG = {
    "-u",
    "--unset",
    "-C",
    "--chdir",
}
_ENV_OPT_BARE = {
    "-",
    "-i",
    "--ignore-environment",
    "-0",
    "--null",
    "--help",
    "--version",
    "-v",
    "--debug",
}

_GIT_SAFE_SUB = {
    "status",
    "diff",
    "log",
    "show",
    "add",
    "commit",
    "push",
    "pull",
    "fetch",
    "stash",
    "branch",
    "tag",
    "remote",
    "blame",
    "rev-parse",
    "ls-files",
    "ls-remote",
    "describe",
    "config",
    "init",
    "clone",
    "version",
    "help",
    "shortlog",
    "cherry",
    "merge-base",
    "symbolic-ref",
    "rev-list",
    "name-rev",
    "cat-file",
    "grep",
}

_NPM_SAFE_SUB = {
    "install",
    "ci",
    "test",
    "run",
    "start",
    "build",
    "pack",
    "publish",
    "version",
    "outdated",
    "list",
    "ls",
    "view",
    "info",
    "ping",
    "cache",
    "exec",
    "npx",
    "audit",
    "fund",
    "doctor",
    "help",
}

_PYTHON_SAFE_MODULES = {
    "pytest",
    "unittest",
    "http.server",
    "pip",
    "build",
    "ensurepip",
    "venv",
    "site",
    "sysconfig",
    "json.tool",
    "ruff",
    "mypy",
    "black",
    "isort",
    "flake8",
    "pylint",
}


@dataclass(frozen=True)
class ShellDecision:
    allowed: bool
    needs_confirm: bool
    reason: str = ""


def normalize_command(command: str) -> str:
    """用 shell 词法解析规范化：处理反斜杠转义、引号，保留 | > 等操作符。"""
    text = (command or "").strip()
    if not text:
        return ""
    try:
        parts = shlex.split(text, posix=True)
    except ValueError:
        parts = text.split()
    if not parts:
        return ""
    return " ".join(parts)


def _strip_benign_redirects(text: str) -> str:
    return _BENIGN_REDIRECT.sub(" ", text).strip()


def _has_unquoted_redirect(text: str) -> bool:
    """检测引号外的重定向操作符（>>? / >| / <…），尊重反斜杠转义。

    识别 bash/zsh 的 ANSI-C 引号 ``$'...'`` 与 ``$"..."``：其中 ``\\`` 转义
    下一字符（含 ``\\'``），避免把引号外的 ``>`` 误判为引号内内容。
    dash 不支持 ANSI-C；与 bash 语义不一致时按更严格（能看见重定向）处理。
    """
    i = 0
    n = len(text)
    # quote: "'" / '"' / "$'" / '$"'
    quote: str | None = None
    while i < n:
        c = text[i]
        if quote == "'":
            if c == "'":
                quote = None
            i += 1
            continue
        if quote in {'"', "$'", '$"'}:
            # 双引号 / ANSI-C / $"..."：反斜杠转义下一字符
            if c == "\\" and i + 1 < n:
                i += 2
                continue
            end = "'" if quote == "$'" else '"'
            if c == end:
                quote = None
            i += 1
            continue
        if c == "\\":
            i += 2 if i + 1 < n else 1
            continue
        # bash/zsh：$'...' / $"..."
        if c == "$" and i + 1 < n and text[i + 1] in {"'", '"'}:
            quote = "$" + text[i + 1]
            i += 2
            continue
        if c in {'"', "'"}:
            quote = c
            i += 1
            continue
        if c == ">":
            return True
        if c == "<":
            j = i + 1
            while j < n and text[j] in " \t":
                j += 1
            if j < n and text[j] != "=":
                return True
            i += 1
            continue
        i += 1
    return False


def _split_shell_segments(text: str) -> list[str]:
    """按 shell 命令分隔符拆段：&&、||、|、;、单个 &、换行（含 \\r\\n）。

    词法尽量贴近 POSIX，并对 bash/zsh 扩展取更严格结果：
    - 引号内的换行与 & / ; / | 是字面量；
    - 引号外的反斜杠让下一字符变字面量；`\\`+换行是续行（删除而非分隔）；
    - `#` 仅在词首（未被转义）时开始注释；
    - 识别 ``$'...'`` / ``$"..."``（ANSI-C / 本地化双引号）：内部 ``\\`` 转义下一字符；
    - 不拆开重定向中的 &：2>&1、&>、>&。
    """
    segments: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(text)
    # quote: "'" / '"' / "$'" / '$"'
    quote: str | None = None
    in_word = False

    def flush() -> None:
        nonlocal in_word
        seg = "".join(buf).strip()
        buf.clear()
        in_word = False
        if seg:
            segments.append(seg)

    while i < n:
        c = text[i]

        if quote is not None:
            buf.append(c)
            if quote == "'":
                if c == "'":
                    quote = None
                i += 1
                continue
            # '"' / "$'" / '$"'：反斜杠转义
            if c == "\\" and i + 1 < n:
                buf.append(text[i + 1])
                i += 2
                continue
            end = "'" if quote == "$'" else '"'
            if c == end:
                quote = None
            i += 1
            continue

        # 引号外反斜杠：下一字符字面量；反斜杠+换行 = 续行
        if c == "\\":
            if i + 1 >= n:
                buf.append(c)
                in_word = True
                i += 1
                continue
            nxt = text[i + 1]
            if nxt == "\r":
                i += 2
                if i < n and text[i] == "\n":
                    i += 1
                continue
            if nxt == "\n":
                i += 2
                continue
            buf.append(c)
            buf.append(nxt)
            in_word = True
            i += 2
            continue

        # bash/zsh ANSI-C / $"..."（相对 dash 取更严：按可转义引号解析）
        if c == "$" and i + 1 < n and text[i + 1] in {"'", '"'}:
            quote = "$" + text[i + 1]
            buf.append(c)
            buf.append(text[i + 1])
            in_word = True
            i += 2
            continue

        if c in {'"', "'"}:
            quote = c
            buf.append(c)
            in_word = True
            i += 1
            continue

        if c == "#" and not in_word:
            # 词首注释到行尾；换行本身仍作为命令分隔由后续迭代处理
            while i < n and text[i] not in "\r\n":
                i += 1
            continue

        if c in " \t":
            buf.append(c)
            in_word = False
            i += 1
            continue

        if c == "\r":
            flush()
            i += 2 if i + 1 < n and text[i + 1] == "\n" else 1
            continue

        if c == "\n":
            flush()
            i += 1
            continue

        if c == "&":
            # &> 重定向：保留在当前段
            if i + 1 < n and text[i + 1] == ">":
                buf.append(c)
                in_word = True
                i += 1
                continue
            # &&
            if i + 1 < n and text[i + 1] == "&":
                flush()
                i += 2
                continue
            # 单个 &（后台/命令分隔）
            flush()
            i += 1
            continue

        if c == "|":
            if i + 1 < n and text[i + 1] == "|":
                flush()
                i += 2
                continue
            flush()
            i += 1
            continue

        if c == ";":
            flush()
            i += 1
            continue

        # >& / 2>&1：'>' 后紧跟 '&' 时，把 & 留在段内，避免误拆
        if c == ">":
            buf.append(c)
            in_word = True
            i += 1
            if i < n and text[i] == "&":
                buf.append("&")
                i += 1
            continue

        buf.append(c)
        in_word = True
        i += 1

    flush()
    return segments


def _tokens(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def _command_base(token: str) -> str:
    base = (token or "").lower().rsplit("/", 1)[-1]
    if base.endswith(".exe"):
        base = base[:-4]
    return base


def _split_string_to_tokens(raw: str) -> list[str] | None:
    """把 env -S / --split-string 的字符串拆成 argv；空串视为无命令。"""
    text = (raw or "").strip()
    if not text:
        return []
    return _tokens(text)


def _unwrap_env(tokens: list[str]) -> list[str] | None:
    """剥开 env 选项与赋值，返回后续真实命令；仅 env 自身则 []；无法解析返回 None。

    `-S` / `--split-string` 的参数是待执行的命令行，必须拆开后作为真实命令返回
    （可再经外层递归处理嵌套的 env）。
    """
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t in {"-S", "--split-string"}:
            if i + 1 >= len(tokens):
                return None
            split_tokens = _split_string_to_tokens(tokens[i + 1])
            if split_tokens is None:
                return None
            # 字符串之后若还有参数，一并纳入检查
            return list(split_tokens) + list(tokens[i + 2 :])
        if t.startswith("-S") and len(t) > 2:
            # 粘连写法：-S'rm -rf sub' → shlex 后多为 '-Srm -rf sub'
            split_tokens = _split_string_to_tokens(t[2:])
            if split_tokens is None:
                return None
            return list(split_tokens) + list(tokens[i + 1 :])
        if t.startswith("--split-string="):
            split_tokens = _split_string_to_tokens(t.split("=", 1)[1])
            if split_tokens is None:
                return None
            return list(split_tokens) + list(tokens[i + 1 :])
        if t in _ENV_OPT_BARE:
            i += 1
            continue
        if t in _ENV_OPT_WITH_ARG:
            i += 2
            continue
        if t.startswith("--unset=") or t.startswith("--chdir="):
            i += 1
            continue
        if t.startswith("-"):
            # 未知选项：保守起见不放行
            return None
        if "=" in t and not t.startswith("=") and t.index("=") > 0:
            i += 1
            continue
        return tokens[i:]
    return []


def _curl_wget_is_stdout_target(value: str) -> bool:
    return value == "-"


# curl：只放行明确的只读选项；未知选项 / 写文件选项 → 需确认
_CURL_SAFE_LONG_BARE = {
    "--silent",
    "--show-error",
    "--fail",
    "--fail-early",
    "--fail-with-body",
    "--head",
    "--include",
    "--verbose",
    "--trace-time",
    "--location",
    "--location-trusted",
    "--get",
    "--compressed",
    "--http1.0",
    "--http1.1",
    "--http2",
    "--http2-prior-knowledge",
    "--http3",
    "--http3-only",
    "--insecure",
    "--ipv4",
    "--ipv6",
    "--raw",
    "--remote-time",
    "--show-headers",
    "--no-progress-meter",
    "--progress-bar",
    "--no-keepalive",
    "--path-as-is",
    "--anyauth",
    "--basic",
    "--digest",
    "--negotiate",
    "--ntlm",
    "--proxytunnel",
    "--list-only",
    "--ftp-pasv",
    "--ssl",
    "--ssl-reqd",
    "--tlsv1",
    "--tlsv1.0",
    "--tlsv1.1",
    "--tlsv1.2",
    "--tlsv1.3",
    "--version",
    "--help",
    "--manual",
    "--next",
}
_CURL_SAFE_LONG_WITH_ARG = {
    "--url",
    "--request",
    "--user-agent",
    "--header",
    "--referer",
    "--max-time",
    "--connect-timeout",
    "--max-redirs",
    "--max-filesize",
    "--retry",
    "--retry-delay",
    "--retry-max-time",
    "--user",
    "--proxy",
    "--proxy-user",
    "--noproxy",
    "--cacert",
    "--capath",
    "--cert",
    "--key",
    "--pass",
    "--pinnedpubkey",
    "--resolve",
    "--connect-to",
    "--interface",
    "--dns-servers",
    "--dns-interface",
    "--proto",
    "--proto-redir",
    "--proto-default",
    "--oauth2-bearer",
    "--unix-socket",
    "--abstract-unix-socket",
    "--range",
    "--time-cond",
    "--write-out",
    "--tls-max",
    "--stderr",  # 仅允许 -（见下方检查）
    "--output",  # 仅允许 -
}
# 短选项：无参
_CURL_SAFE_SHORT_BARE = set("sSfivLkIg46Vn#")
# 短选项：带参（下一 token 或粘连）
_CURL_SAFE_SHORT_WITH_ARG = {
    "X": None,  # 任意
    "H": None,
    "A": None,
    "e": None,
    "m": None,
    "u": None,
    "x": None,
    "w": None,
    "r": None,
    "Y": None,
    "y": None,
    "z": None,
    "o": "-",  # 仅 stdout
}


def _curl_writeout_or_atfile_unsafe(opt: str, arg: str) -> bool:
    """-w/--write-out 的 %output{文件}、以及 -H/-w 等以 @ 读本地文件 → 不安全。"""
    if opt in {"-w", "--write-out"}:
        if "%output{" in arg or arg.startswith("@"):
            return True
    if opt in {"-H", "--header", "--proxy-header"}:
        if arg.startswith("@"):
            return True
    return False


def _is_safe_curl(tokens: list[str]) -> bool:
    """curl 默认打到 stdout；仅允许明确的只读选项，未知选项需确认。"""
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name == "--output" or name == "--stderr":
                target = val if eq else (tokens[i + 1] if i + 1 < len(tokens) else None)
                if target is None or not _curl_wget_is_stdout_target(target):
                    return False
                i += 1 if eq else 2
                continue
            if name in _CURL_SAFE_LONG_BARE:
                i += 1
                continue
            if name in _CURL_SAFE_LONG_WITH_ARG:
                if eq:
                    if _curl_writeout_or_atfile_unsafe(name, val):
                        return False
                    i += 1
                elif i + 1 < len(tokens):
                    if _curl_writeout_or_atfile_unsafe(name, tokens[i + 1]):
                        return False
                    i += 2
                else:
                    return False
                continue
            # 未知长选项（含写文件 / 外置配置 / libcurl 等）→ 需确认
            return False
        if t == "-" or not t.startswith("-"):
            i += 1
            continue
        # 短选项簇
        opts = t[1:]
        j = 0
        while j < len(opts):
            c = opts[j]
            if c in _CURL_SAFE_SHORT_WITH_ARG:
                allowed_val = _CURL_SAFE_SHORT_WITH_ARG[c]
                rest = opts[j + 1 :]
                opt_name = f"-{c}"
                if rest:
                    if allowed_val is not None and rest != allowed_val:
                        return False
                    if _curl_writeout_or_atfile_unsafe(opt_name, rest):
                        return False
                    j = len(opts)
                    break
                if i + 1 >= len(tokens):
                    return False
                if allowed_val is not None and tokens[i + 1] != allowed_val:
                    return False
                if _curl_writeout_or_atfile_unsafe(opt_name, tokens[i + 1]):
                    return False
                i += 1
                j = len(opts)
                break
            if c in _CURL_SAFE_SHORT_BARE:
                j += 1
                continue
            return False
        i += 1
    return True


# wget：必须明确 stdout，且选项限于只读白名单
_WGET_SAFE_LONG_BARE = {
    "--quiet",
    "--no-verbose",
    "--verbose",
    "--no-check-certificate",
    "--https-only",
    "--spider",
    "--server-response",
    "--debug",
    "--version",
    "--help",
    "--no-hsts",
}
_WGET_SAFE_LONG_WITH_ARG = {
    "--output-document",  # 仅 -
    "--user-agent",
    "--header",
    "--referer",
    "--timeout",
    "--connect-timeout",
    "--dns-timeout",
    "--read-timeout",
    "--tries",
    "--wait",
    "--waitretry",
    "--limit-rate",
    "--bind-address",
    "--proxy-user",
    "--proxy-password",
    "--user",
    "--password",
    "--certificate",
    "--private-key",
    "--ca-certificate",
    "--ca-directory",
    "--method",
    "--body-data",
    "--post-data",
}
_WGET_SAFE_SHORT_BARE = set("qnvStd")
_WGET_SAFE_SHORT_WITH_ARG = {
    "O": "-",
    "U": None,
    "t": None,
    "T": None,
    "w": None,
}


def _is_safe_wget(tokens: list[str]) -> bool:
    """wget 默认写当前目录文件，故默认需确认。

    仅当明确输出到标准输出（-O- / -O - / --output-document=-）且选项均在只读白名单时放行。
    """
    has_stdout = False
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name == "--output-document":
                target = val if eq else (tokens[i + 1] if i + 1 < len(tokens) else None)
                if target is None or not _curl_wget_is_stdout_target(target):
                    return False
                has_stdout = True
                i += 1 if eq else 2
                continue
            if name in _WGET_SAFE_LONG_BARE:
                i += 1
                continue
            if name in _WGET_SAFE_LONG_WITH_ARG:
                if eq:
                    i += 1
                elif i + 1 < len(tokens):
                    i += 2
                else:
                    return False
                continue
            return False
        if t == "-" or not t.startswith("-"):
            i += 1
            continue
        opts = t[1:]
        j = 0
        while j < len(opts):
            c = opts[j]
            if c in _WGET_SAFE_SHORT_WITH_ARG:
                allowed_val = _WGET_SAFE_SHORT_WITH_ARG[c]
                rest = opts[j + 1 :]
                if rest:
                    if allowed_val is not None and not _curl_wget_is_stdout_target(rest):
                        return False
                    if c == "O":
                        has_stdout = True
                    j = len(opts)
                    break
                if i + 1 >= len(tokens):
                    return False
                if allowed_val is not None and not _curl_wget_is_stdout_target(tokens[i + 1]):
                    return False
                if c == "O":
                    has_stdout = True
                i += 1
                j = len(opts)
                break
            if c in _WGET_SAFE_SHORT_BARE:
                j += 1
                continue
            return False
        i += 1
    return has_stdout


def _is_safe_curl_wget(tokens: list[str]) -> bool:
    base = _command_base(tokens[0])
    if base == "wget":
        return _is_safe_wget(tokens)
    return _is_safe_curl(tokens)


def _is_safe_httpie(tokens: list[str]) -> bool:
    """HTTPie：只放行常见只读选项；下载/写文件/session 与未知选项需确认。"""
    safe_long_bare = {
        "--verbose",
        "--headers",
        "--body",
        "--json",
        "--form",
        "--follow",
        "--all",
        "--stream",
        "--check-status",
        "--ignore-stdin",
        "--offline",
        "--version",
        "--help",
        "--debug",
        "--traceback",
    }
    safe_long_with_arg = {
        "--auth",
        "--auth-type",
        "--print",
        "--pretty",
        "--style",
        "--timeout",
        "--verify",
        "--cert",
        "--ssl",
        "--proxy",
        "--default-scheme",
    }
    safe_short_bare = set("vhbjfAS")
    safe_short_with_arg = {"a", "p"}
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t.startswith("--"):
            name, eq, _val = t.partition("=")
            if name in safe_long_bare:
                i += 1
                continue
            if name in safe_long_with_arg:
                if eq:
                    i += 1
                elif i + 1 < len(tokens):
                    i += 2
                else:
                    return False
                continue
            return False
        if t.startswith("-") and t != "-":
            opts = t[1:]
            j = 0
            while j < len(opts):
                c = opts[j]
                if c in {"d", "o"}:  # --download / --output
                    return False
                if c in safe_short_with_arg:
                    rest = opts[j + 1 :]
                    if rest:
                        j = len(opts)
                        break
                    if i + 1 >= len(tokens):
                        return False
                    i += 1
                    j = len(opts)
                    break
                if c in safe_short_bare:
                    j += 1
                    continue
                return False
            i += 1
            continue
        # name=@file / file@data.bin：把本地文件作为请求体/字段外传
        if "@" in t:
            return False
        i += 1
    return True


def _is_safe_httpx_cli(tokens: list[str]) -> bool:
    """httpx CLI：只放行常见只读选项；写文件与未知选项需确认。"""
    safe_long_bare = {
        "--verbose",
        "--quiet",
        "--headers",
        "--follow-redirects",
        "--http2",
        "--help",
        "--version",
    }
    safe_long_with_arg = {
        "--timeout",
        "--method",
        "--json",
        "--data",
        "--auth",
        "--header",
    }
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t in {"-o", "--output", "--save-as"} or t.startswith("--output=") or t.startswith("--save-as="):
            return False
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name in safe_long_bare:
                i += 1
                continue
            if name in safe_long_with_arg:
                if eq:
                    if name == "--data" and val.startswith("@"):
                        return False
                    i += 1
                elif i + 1 < len(tokens):
                    if name == "--data" and tokens[i + 1].startswith("@"):
                        return False
                    i += 2
                else:
                    return False
                continue
            return False
        if t.startswith("-") and t != "-":
            # 未知短选项保守需确认（除已单独拦截的 -o）
            return False
        i += 1
    return True


def _gnu_long_uniquely_matches(name: str, targets: set[str], all_options: set[str]) -> bool:
    """GNU 长选项唯一前缀：name 在 all_options 中是否唯一对应 targets 之一。

    例如 sort 的 ``--o`` / ``--ou`` 唯一对应 ``--output``；``--c`` 同时前缀
    ``--check`` 与 ``--compress-program`` 时不算唯一（GNU 会报 ambiguous）。
    精确全名优先（``--output`` 即使还有 ``--output-indicator-*`` 也算命中）。
    """
    if not name.startswith("--") or name == "--":
        return False
    if name in all_options:
        return name in targets
    matches = [opt for opt in all_options if opt.startswith(name)]
    return len(matches) == 1 and matches[0] in targets


# sort(1) 长选项全集（用于唯一前缀判定；危险项：写文件 / 外部压缩程序）
_SORT_LONG_OPTIONS = {
    "--ignore-leading-blanks",
    "--dictionary-order",
    "--ignore-case",
    "--general-numeric-sort",
    "--human-numeric-sort",
    "--ignore-nonprinting",
    "--month-sort",
    "--numeric-sort",
    "--random-sort",
    "--random-source",
    "--reverse",
    "--sort",
    "--version-sort",
    "--batch-size",
    "--check",
    "--compress-program",
    "--debug",
    "--files0-from",
    "--key",
    "--merge",
    "--output",
    "--stable",
    "--buffer-size",
    "--field-separator",
    "--temporary-directory",
    "--parallel",
    "--unique",
    "--zero-terminated",
    "--help",
    "--version",
}
_SORT_DANGEROUS_LONG = {"--output", "--compress-program"}

# git grep 长选项（含常见 --no- 形态），用于 --open-files-in-pager 唯一前缀
_GIT_GREP_LONG_OPTIONS = {
    "--cached",
    "--no-cached",
    "--no-index",
    "--index",
    "--untracked",
    "--no-untracked",
    "--exclude-standard",
    "--no-exclude-standard",
    "--recurse-submodules",
    "--no-recurse-submodules",
    "--invert-match",
    "--no-invert-match",
    "--ignore-case",
    "--no-ignore-case",
    "--word-regexp",
    "--no-word-regexp",
    "--text",
    "--no-text",
    "--textconv",
    "--no-textconv",
    "--recursive",
    "--no-recursive",
    "--max-depth",
    "--extended-regexp",
    "--no-extended-regexp",
    "--basic-regexp",
    "--no-basic-regexp",
    "--fixed-strings",
    "--no-fixed-strings",
    "--perl-regexp",
    "--no-perl-regexp",
    "--line-number",
    "--no-line-number",
    "--column",
    "--no-column",
    "--full-name",
    "--no-full-name",
    "--files-with-matches",
    "--no-files-with-matches",
    "--name-only",
    "--no-name-only",
    "--files-without-match",
    "--no-files-without-match",
    "--null",
    "--no-null",
    "--only-matching",
    "--no-only-matching",
    "--count",
    "--no-count",
    "--color",
    "--no-color",
    "--break",
    "--no-break",
    "--heading",
    "--no-heading",
    "--context",
    "--no-context",
    "--before-context",
    "--no-before-context",
    "--after-context",
    "--no-after-context",
    "--threads",
    "--no-threads",
    "--show-function",
    "--no-show-function",
    "--function-context",
    "--no-function-context",
    "--and",
    "--or",
    "--not",
    "--quiet",
    "--no-quiet",
    "--all-match",
    "--no-all-match",
    "--open-files-in-pager",
    "--no-open-files-in-pager",
    "--ext-grep",
    "--no-ext-grep",
    "--max-count",
    "--no-max-count",
}
_GIT_GREP_DANGEROUS_LONG = {"--open-files-in-pager"}


def _is_safe_sort(tokens: list[str]) -> bool:
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t == "-o":
            return False
        if t.startswith("--"):
            name = t.partition("=")[0]
            # 写文件 / 调用外部压缩程序：按 GNU 唯一前缀匹配（含 --o / --ou / --co）
            if _gnu_long_uniquely_matches(name, _SORT_DANGEROUS_LONG, _SORT_LONG_OPTIONS):
                return False
        if t.startswith("-") and not t.startswith("--"):
            # 短选项中的 -o（可粘连 -oFILE）
            opts = t[1:]
            j = 0
            while j < len(opts):
                if opts[j] == "o":
                    return False
                j += 1
        i += 1
    return True


# less(1) 长选项（用于 --log-file / --LOG-FILE 唯一前缀；大小写敏感）
_LESS_LONG_OPTIONS = {
    "--help",
    "--version",
    "--quiet",
    "--silent",
    "--tilde",
    "--chop-long-lines",
    "--exit-on-eof",
    "--ignore-case",
    "--IGNORE-CASE",
    "--quit-if-one-screen",
    "--RAW-CONTROL-CHARS",
    "--raw-control-chars",
    "--squeeze-blank-lines",
    "--status-column",
    "--underline-special",
    "--tabs",
    "--search-skip-screen",
    "--window",
    "--buffers",
    "--clear-screen",
    "--CLEAR-SCREEN",
    "--dumb",
    "--quit-at-eof",
    "--QUIT-AT-EOF",
    "--shift",
    "--line-numbers",
    "--log-file",
    "--LOG-FILE",
    "--follow-name",
    "--hilite-unread",
    "--HILITE-UNREAD",
    "--no-init",
    "--no-keypad",
    "--old-bot",
    "--pattern",
    "--prompt",
    "--quit-on-intr",
    "--redraw-on-quit",
    "--rscroll",
    "--save-marks",
    "--incsearch",
    "--use-backslash",
    "--wheel-lines",
    "--wordwrap",
}
_LESS_DANGEROUS_LONG = {"--log-file", "--LOG-FILE"}

# file(1) 长选项（用于 --compile 唯一前缀；--c 同时前缀 compile/checking-printout 不算唯一）
_FILE_LONG_OPTIONS = {
    "--help",
    "--version",
    "--magic-file",
    "--uncompress",
    "--uncompress-noreport",
    "--brief",
    "--checking-printout",
    "--exclude",
    "--exclude-quiet",
    "--files-from",
    "--separator",
    "--mime",
    "--apple",
    "--extension",
    "--mime-type",
    "--mime-encoding",
    "--keep-going",
    "--list",
    "--dereference",
    "--no-dereference",
    "--no-buffer",
    "--no-pad",
    "--print0",
    "--preserve-date",
    "--parameter",
    "--compile",
}
_FILE_DANGEROUS_LONG = {"--compile"}

# git diff/log/show 常见长选项（用于 --ext-diff / --textconv 唯一前缀；勿误伤 --text）
_GIT_DIFF_LONG_OPTIONS = {
    "--cached",
    "--staged",
    "--no-index",
    "--exit-code",
    "--quiet",
    "--raw",
    "--patch",
    "--no-patch",
    "--unified",
    "--output",
    "--output-indicator-new",
    "--output-indicator-old",
    "--output-indicator-context",
    "--stat",
    "--compact-summary",
    "--numstat",
    "--shortstat",
    "--dirstat",
    "--summary",
    "--name-only",
    "--name-status",
    "--color",
    "--no-color",
    "--color-moved",
    "--no-color-moved",
    "--word-diff",
    "--word-diff-regex",
    "--color-words",
    "--no-renames",
    "--rename-empty",
    "--no-rename-empty",
    "--check",
    "--ws-error-highlight",
    "--full-index",
    "--binary",
    "--abbrev",
    "--break-rewrites",
    "--find-renames",
    "--find-copies",
    "--find-copies-harder",
    "--irreversible-delete",
    "--diff-filter",
    "--find-object",
    "--pickaxe-all",
    "--pickaxe-regex",
    "--relative",
    "--no-relative",
    "--text",
    "--no-text",
    "--ext-diff",
    "--no-ext-diff",
    "--textconv",
    "--no-textconv",
    "--ignore-space-at-eol",
    "--ignore-space-change",
    "--ignore-all-space",
    "--ignore-blank-lines",
    "--ignore-cr-at-eol",
    "--ignore-matching-lines",
    "--inter-hunk-context",
    "--function-context",
    "--exit-code",
    "--quiet",
    "--ext-diff",
    "--textconv",
    "--indent-heuristic",
    "--no-indent-heuristic",
    "--histogram",
    "--diff-algorithm",
    "--anchored",
    "--word-diff",
    "--patch-with-stat",
    "--patch-with-raw",
    "--base",
    "--ours",
    "--theirs",
    "--merge-base",
}
_GIT_DIFF_DANGEROUS_LONG = {"--ext-diff", "--textconv", "--output"}


def _is_safe_less(tokens: list[str]) -> bool:
    for t in tokens[1:]:
        if t in {"-o", "-O"} or t.startswith("-o") or t.startswith("-O"):
            return False
        if t.startswith("--"):
            name = t.partition("=")[0]
            if _gnu_long_uniquely_matches(name, _LESS_DANGEROUS_LONG, _LESS_LONG_OPTIONS):
                return False
            continue
        # +command / +!shell：可触发编辑器命令，保守需确认
        if t.startswith("+") and "!" in t:
            return False
    return True


def _is_safe_rg(tokens: list[str]) -> bool:
    for t in tokens[1:]:
        if t in {"--pre", "--hostname-bin"}:
            return False
        if t.startswith("--pre=") or t.startswith("--hostname-bin="):
            return False
    return True


def _is_safe_file_cmd(tokens: list[str]) -> bool:
    for t in tokens[1:]:
        if t.startswith("--"):
            name = t.partition("=")[0]
            # --comp / --com 唯一对应 --compile；ambiguous 的 --c 不拦截
            if _gnu_long_uniquely_matches(name, _FILE_DANGEROUS_LONG, _FILE_LONG_OPTIONS):
                return False
            continue
        if t.startswith("-") and not t.startswith("--"):
            # 短选项簇：-Cm / -bC / -mC 中的大写 C 为 --compile
            if "C" in t[1:]:
                return False
    return True


def _is_safe_tree(tokens: list[str]) -> bool:
    for t in tokens[1:]:
        if t in {"-o", "--output"} or t.startswith("--output="):
            return False
        if t.startswith("-o") and not t.startswith("--"):
            return False
    return True


def _is_safe_uniq(tokens: list[str]) -> bool:
    """uniq [OPTION]... [INPUT [OUTPUT]]：第二个位置参数是输出文件。"""
    positional = 0
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t.startswith("-") and t != "-":
            # 常见带参短选项：-f/-s/-w
            if t in {"-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"} or t.startswith(
                "--skip-fields="
            ) or t.startswith("--skip-chars=") or t.startswith("--check-chars="):
                name, eq, _ = t.partition("=")
                if not eq and t in {"-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"}:
                    i += 2
                    continue
                i += 1
                continue
            if len(t) > 2 and t[1] in "fsw" and not t.startswith("--"):
                # -f1 粘连
                i += 1
                continue
            i += 1
            continue
        positional += 1
        if positional >= 2:
            return False
        i += 1
    return True


def _is_safe_git_config(tokens: list[str]) -> bool:
    """只放行读取形态；写入（含 alias/pager/fsmonitor/sshCommand/--unset）需确认。"""
    args = tokens[2:]
    write_flags = {
        "--unset",
        "--unset-all",
        "--add",
        "--replace-all",
        "--rename-section",
        "--remove-section",
        "--edit",
        "-e",
    }
    write_subcommands = {
        "edit",
        "set",
        "unset",
        "rename-section",
        "remove-section",
        "add",
    }
    read_flags = {
        "--get",
        "--get-all",
        "--get-regexp",
        "--get-urlmatch",
        "--list",
        "-l",
        "--name-only",
        "--show-origin",
        "--show-scope",
        "--help",
        "-h",
    }
    for a in args:
        name = a.split("=", 1)[0]
        if a in write_flags or name in write_flags:
            return False
    if any(a in read_flags or a.split("=", 1)[0] in read_flags for a in args):
        return True
    non_opts = [a for a in args if not a.startswith("-")]
    if non_opts and non_opts[0].lower() in write_subcommands:
        return False
    # git config key        → 读取
    # git config key value  → 写入
    return len(non_opts) <= 1


def _is_safe_git(tokens: list[str]) -> bool:
    if len(tokens) < 2:
        return False
    sub = tokens[1].lower()
    if sub not in _GIT_SAFE_SUB:
        return False
    joined = " ".join(tokens[1:]).lower()
    if sub == "push" and re.search(r"(^|\s)(-f|--force|--force-with-lease)(\s|$)", joined):
        return False
    if sub == "branch" and re.search(r"(^|\s)(-D|-d|--delete)(\s|$)", joined):
        return False
    if sub == "stash" and re.search(r"(^|\s)(drop|clear)(\s|$)", joined):
        return False
    if sub == "config":
        return _is_safe_git_config(tokens)
    if sub in {"diff", "log", "show"}:
        for t in tokens[2:]:
            if not t.startswith("--"):
                continue
            name = t.partition("=")[0]
            # --ext / --textc 等唯一前缀 → --ext-diff / --textconv；
            # --text 同时前缀 --text 与 --textconv，不算唯一，仍放行
            if _gnu_long_uniquely_matches(name, _GIT_DIFF_DANGEROUS_LONG, _GIT_DIFF_LONG_OPTIONS):
                return False
    if sub == "grep":
        for t in tokens[2:]:
            if t.startswith("--"):
                name = t.partition("=")[0]
                # --open / --op 等唯一前缀 → --open-files-in-pager
                if _gnu_long_uniquely_matches(name, _GIT_GREP_DANGEROUS_LONG, _GIT_GREP_LONG_OPTIONS):
                    return False
                continue
            # -O / -O<pager> 粘连，或短选项簇中的 O（如 -nO / -nOsh / -inO）
            if t.startswith("-") and "O" in t[1:]:
                return False
    return True


def _is_safe_python(tokens: list[str]) -> bool:
    """允许 python script.py / python -m pytest；不允许 python -c。

    `-m` 模块名必须精确匹配白名单（不再按根模块前缀放行）。
    带参解释器选项（-W/-X/--check-hash-based-pycs）会跳过其参数；
    短选项簇中的 `-m`（如 `-Im`）同样检查模块名。
    """
    if not tokens:
        return False
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t == "-c" or (t.startswith("-c") and not t.startswith("--") and len(t) > 2):
            return False
        if t == "-m":
            if i + 1 >= len(tokens):
                return False
            return tokens[i + 1] in _PYTHON_SAFE_MODULES
        if t.startswith("-m") and not t.startswith("--") and len(t) > 2:
            return t[2:] in _PYTHON_SAFE_MODULES
        if t == "-":
            return False
        if t in {"-W", "-X", "--check-hash-based-pycs"}:
            i += 2
            continue
        if t.startswith("--check-hash-based-pycs="):
            i += 1
            continue
        if t.startswith("-W") and len(t) > 2:
            i += 1
            continue
        if t.startswith("-X") and not t.startswith("--") and len(t) > 2:
            i += 1
            continue
        if t.startswith("--"):
            i += 1
            continue
        if t.startswith("-"):
            opts = t[1:]
            j = 0
            while j < len(opts):
                c = opts[j]
                if c == "c":
                    return False
                if c == "m":
                    rest = opts[j + 1 :]
                    if rest:
                        return rest in _PYTHON_SAFE_MODULES
                    if i + 1 >= len(tokens):
                        return False
                    return tokens[i + 1] in _PYTHON_SAFE_MODULES
                if c in {"W", "X"}:
                    rest = opts[j + 1 :]
                    if rest:
                        j = len(opts)
                        break
                    i += 1
                    j = len(opts)
                    break
                j += 1
            i += 1
            continue
        return True
    return False


def _awk_word_at(text: str, start: int, word: str) -> bool:
    """text[start:] 是否以独立词 word 开头（两侧非标识符字符）。"""
    n = len(word)
    if start + n > len(text) or text[start : start + n] != word:
        return False
    if start > 0 and (text[start - 1].isalnum() or text[start - 1] == "_"):
        return False
    end = start + n
    if end < len(text) and (text[end].isalnum() or text[end] == "_"):
        return False
    return True


def _awk_skip_string(text: str, i: int) -> int:
    """跳过从 i 起的 awk 字符串字面量（单/双引号），返回越过结尾引号后的下标。"""
    n = len(text)
    quote = text[i]
    i += 1
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            i += 2
            continue
        if c == quote:
            return i + 1
        i += 1
    return n


def _awk_print_stmt_has_redirect(text: str, i: int) -> bool:
    """从 print/printf 关键字之后扫描到语句结束，是否出现输出重定向 > / >>。

    ``>=`` 视为比较运算符，不算重定向。字符串内的 ``>`` 忽略。
    """
    n = len(text)
    while i < n:
        c = text[i]
        if c in ";}":
            return False
        if c in {"'", '"'}:
            i = _awk_skip_string(text, i)
            continue
        if c == ">":
            if i + 1 < n and text[i + 1] == ">":
                return True
            if i + 1 < n and text[i + 1] == "=":
                i += 2
                continue
            return True
        i += 1
    return False


def _awk_has_print_redirect(text: str) -> bool:
    """检测 awk 程序中 print/printf 的输出重定向；普通比较 ``$1 > 3`` 不触发。"""
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c in {"'", '"'}:
            i = _awk_skip_string(text, i)
            continue
        # 先匹配更长的 printf，避免被 print 前缀吃掉
        if _awk_word_at(text, i, "printf"):
            if _awk_print_stmt_has_redirect(text, i + 6):
                return True
            i += 6
            continue
        if _awk_word_at(text, i, "print"):
            if _awk_print_stmt_has_redirect(text, i + 5):
                return True
            i += 5
            continue
        i += 1
    return False


# mawk / gawk 的 -W 实现选项名（不含 =value）；用于缩写与未知项判定
_AWK_W_OPTIONS = {
    # mawk
    "version",
    "compat",
    "dump",
    "help",
    "interactive",
    "exec",
    "posix",
    "random",
    "sprintf",
    "usage",
    # gawk（含历史别名）
    "traditional",
    "copyleft",
    "copyright",
    "dump-variables",
    "gen-po",
    "gen-pot",
    "lint",
    "lint-old",
    "non-decimal-data",
    "profile",
    "re-interval",
    "source",
    "use-lc-numeric",
}

# gawk 长选项全集（唯一前缀 / 歧义含危险项时取更严）
_AWK_LONG_OPTIONS = {
    "--field-separator",
    "--assign",
    "--file",
    "--characters-as-bytes",
    "--traditional",
    "--compat",
    "--copyright",
    "--copyleft",
    "--dump-variables",
    "--debug",
    "--source",
    "--exec",
    "--gen-pot",
    "--gen-po",
    "--help",
    "--include",
    "--trace",
    "--csv",
    "--load",
    "--lint",
    "--lint-old",
    "--bignum",
    "--non-decimal-data",
    "--use-lc-numeric",
    "--pretty-print",
    "--optimize",
    "--no-optimize",
    "--profile",
    "--posix",
    "--re-interval",
    "--sandbox",
    "--usage",
    "--version",
}

# 外部程序 / 库 / 扩展来源（内容对策略不可见）
_AWK_LONG_EXTERNAL_SOURCE = {"--exec", "--file", "--include", "--load"}


def _awk_w_name_is_unsafe(name: str) -> bool:
    """-W 选项名（可缩写）：exec 及其前缀需确认；未知实现选项也需确认。"""
    key = (name or "").lower().split("=", 1)[0].strip()
    if not key:
        return True
    matches = [opt for opt in _AWK_W_OPTIONS if opt.startswith(key)]
    if not matches:
        return True
    # 歧义时若候选含 exec，取更严（需确认）
    return "exec" in matches


def _awk_long_is_external_source(name: str) -> bool:
    """GNU 长选项：唯一前缀命中外部来源，或歧义候选含外部来源 → 需确认。"""
    if not name.startswith("--") or name == "--":
        return False
    if name in _AWK_LONG_OPTIONS:
        return name in _AWK_LONG_EXTERNAL_SOURCE
    matches = [opt for opt in _AWK_LONG_OPTIONS if opt.startswith(name)]
    if not matches:
        return False
    return any(m in _AWK_LONG_EXTERNAL_SOURCE for m in matches)


def _is_safe_awk(tokens: list[str]) -> bool:
    """简单文本处理可放行；含 system()/管道/getline、外部程序/库/扩展、print 重定向的需确认。"""
    joined = " ".join(tokens[1:])
    if re.search(r"\bsystem\s*\(", joined, re.I):
        return False
    if re.search(r"\bgetline\b", joined, re.I):
        return False
    if "|" in joined:
        return False
    # gawk @include / @load：引入外部源文件或扩展，内容不可见
    if re.search(r"@\s*(include|load)\b", joined, re.I):
        return False
    # 仅拦 print/printf 的 > / >> 输出重定向，不误伤比较运算符
    if _awk_has_print_redirect(joined):
        return False
    i = 1
    while i < len(tokens):
        t = tokens[i]
        # 扩展库 -l / --load
        if t in {"-l", "--load"} or t.startswith("--load="):
            return False
        if t.startswith("-l") and not t.startswith("--") and len(t) > 2:
            return False
        # 外部程序文件 -f / --file
        if t in {"-f", "--file"} or t.startswith("--file="):
            return False
        if t.startswith("-f") and not t.startswith("--") and len(t) > 2:
            return False
        # gawk -E / -Efile：与 -f 类似，程序来自外部文件
        if t == "-E" or (t.startswith("-E") and not t.startswith("--") and len(t) > 2):
            return False
        # gawk -i / --include：加载库文件（含历史的 -i inplace）
        if t in {"-i", "--include"} or t.startswith("--include="):
            return False
        if t.startswith("-i") and not t.startswith("--") and len(t) > 2:
            return False
        # mawk/gawk -W …：exec 及其缩写从外部文件读程序
        if t == "-W":
            if i + 1 >= len(tokens) or _awk_w_name_is_unsafe(tokens[i + 1]):
                return False
            i += 2
            continue
        if t.startswith("-W") and len(t) > 2:
            if _awk_w_name_is_unsafe(t[2:]):
                return False
            i += 1
            continue
        # GNU 长选项唯一前缀：--exec / --include / --load / --file
        if t.startswith("--"):
            name = t.split("=", 1)[0]
            if _awk_long_is_external_source(name):
                return False
            i += 1
            continue
        i += 1
    return True


def _is_safe_segment(segment: str) -> bool:
    return _is_safe_tokens(_tokens(segment))


def _is_safe_tokens(tokens: list[str]) -> bool:
    if not tokens:
        return False
    base = _command_base(tokens[0])

    if base in {"env"}:
        rest = _unwrap_env(tokens)
        if rest is None:
            return False
        if not rest:
            return True
        return _is_safe_tokens(rest)
    if base in {"awk", "gawk", "mawk", "nawk"}:
        return _is_safe_awk(tokens)
    if base in {"git"}:
        return _is_safe_git(tokens)
    if base in {"python", "python3", "py"}:
        return _is_safe_python(tokens)
    if base == "cp":
        joined = " ".join(tokens).lower()
        # cp /dev/null 用于清空文件，需确认
        if "/dev/null" in joined or re.search(r"(^|[\s/\\])nul(\s|$)", joined):
            return False
        return True
    if base in {"npm", "pnpm", "yarn", "bun"}:
        if len(tokens) < 2:
            return False
        sub = tokens[1].lower()
        if base == "npm" and sub == "uninstall" and any(t in {"-g", "--global"} for t in tokens[2:]):
            return False
        return sub in _NPM_SAFE_SUB or base in {"pnpm", "yarn", "bun"}
    if base in {"pip", "pip3"}:
        return len(tokens) >= 2 and tokens[1].lower() in {
            "install",
            "list",
            "show",
            "freeze",
            "check",
            "wheel",
            "download",
            "help",
        }
    if base in {"uv"}:
        return len(tokens) >= 2 and tokens[1].lower() in {
            "sync",
            "pip",
            "run",
            "add",
            "remove",
            "lock",
            "tree",
            "version",
            "python",
            "venv",
            "build",
            "help",
        }
    if base in {"poetry"}:
        return len(tokens) >= 2 and tokens[1].lower() in {
            "install",
            "add",
            "remove",
            "lock",
            "run",
            "show",
            "version",
            "check",
            "build",
            "help",
        }
    if base in {"cargo"}:
        return len(tokens) >= 2 and tokens[1].lower() in {
            "build",
            "test",
            "check",
            "run",
            "clippy",
            "fmt",
            "tree",
            "metadata",
            "fetch",
            "help",
            "version",
        }
    if base in {"go"}:
        return len(tokens) >= 2 and tokens[1].lower() in {
            "test",
            "build",
            "run",
            "vet",
            "fmt",
            "mod",
            "list",
            "version",
            "env",
            "help",
        }
    # make/gmake/mvn/gradle/gradlew：构建文件/插件可删文件，默认需确认
    if base in {"make", "gmake", "mvn", "gradle", "gradlew"}:
        return False
    if base in {"ruff", "black", "isort", "mypy", "flake8", "pylint", "pytest"}:
        return True
    if base in {"docker"}:
        return len(tokens) >= 2 and tokens[1].lower() in {
            "build",
            "images",
            "ps",
            "logs",
            "inspect",
            "version",
            "info",
            "compose",
            "pull",
            "tag",
            "help",
        }
    # sed：脚本可含 e 执行 / w 写文件 / -f 外置脚本等，默认需确认（只读替换一并确认，可接受）
    if base in {"sed"}:
        return False
    if base in {"curl", "wget"}:
        return _is_safe_curl_wget(tokens)
    if base == "http":
        return _is_safe_httpie(tokens)
    if base == "httpx":
        return _is_safe_httpx_cli(tokens)
    if base == "sort":
        return _is_safe_sort(tokens)
    if base == "uniq":
        return _is_safe_uniq(tokens)
    if base == "less":
        return _is_safe_less(tokens)
    if base == "rg":
        return _is_safe_rg(tokens)
    if base == "file":
        return _is_safe_file_cmd(tokens)
    if base == "tree":
        return _is_safe_tree(tokens)
    if base in {"find"}:
        joined = " ".join(tokens[1:]).lower()
        if re.search(
            r"(^|\s)-(delete|exec|execdir|fprint|fprintf|fls|fprint0|ok|okdir)(\s|$)",
            joined,
        ):
            return False
        return True
    if base in _SAFE_BINARIES:
        return True
    if base in {"bash", "sh", "zsh", "dash", "node", "nodejs", "deno", "ruby", "perl"}:
        # 解释器直接跑脚本文件在白名单外需确认（内容不可见）；
        # 但「正常开发」允许 python script.py；shell/node -e/-c 一律需确认。
        return False
    return False


def is_allowlisted_command(command: str) -> bool:
    """判断规范化后的命令是否属于可直接放行的安全/开发命令。"""
    text = (command or "").strip()
    if not text:
        return False
    if _CMD_SUBST.search(text) or _EVAL_WORD.search(text):
        return False
    stripped = _strip_benign_redirects(text)
    if _has_unquoted_redirect(stripped):
        return False
    segments = _split_shell_segments(stripped)
    if not segments:
        return False
    return all(_is_safe_segment(seg) for seg in segments)


def inspect_shell(command: str) -> ShellDecision:
    text = normalize_command(command)
    if not text:
        return ShellDecision(False, False, "空命令")
    for pat in _DENY:
        if pat.search(text):
            return ShellDecision(False, False, f"拒绝执行高危命令（匹配安全策略）: {text}")
    # 原始命令也查一遍 deny（防止规范化丢掉的危险形态）
    raw = (command or "").strip()
    if raw != text:
        for pat in _DENY:
            if pat.search(raw):
                return ShellDecision(False, False, f"拒绝执行高危命令（匹配安全策略）: {raw}")
    # 白名单以原文为准（引号感知分段）。规范化会去掉引号并把换行收成空格，
    # 若再用规范化结果做 AND，会把 echo "a\nb" / echo "a & b" 误判为需确认。
    # deny 仍两侧检查，保留 r\m 等反斜杠规范化。
    if is_allowlisted_command(raw):
        return ShellDecision(True, False, "")
    return ShellDecision(True, True, f"该命令可能有破坏性，需要确认: {text}")

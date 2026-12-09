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


def _split_shell_segments(text: str) -> list[str]:
    return [seg.strip() for seg in re.split(r"(?:&&|\|\||\||;)", text) if seg.strip()]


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


def _is_safe_awk(tokens: list[str]) -> bool:
    """简单文本处理可放行；含 system()/管道/getline 的需确认。"""
    joined = " ".join(tokens[1:])
    if re.search(r"\bsystem\s*\(", joined, re.I):
        return False
    if re.search(r"\bgetline\b", joined, re.I):
        return False
    # awk 程序里的 | "cmd" 可执行外部命令
    if "|" in joined:
        return False
    return True


def _curl_wget_is_stdout_target(value: str) -> bool:
    return value == "-"


def _is_safe_wget(tokens: list[str]) -> bool:
    """wget 默认把内容写成当前目录文件，故默认需确认。

    仅当明确输出到标准输出（-O- / -O - / --output-document=-）且无其它写文件选项时放行。
    """
    has_stdout = False
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name == "--output-document":
                if eq and _curl_wget_is_stdout_target(val):
                    has_stdout = True
                    i += 1
                    continue
                if not eq and i + 1 < len(tokens) and _curl_wget_is_stdout_target(tokens[i + 1]):
                    has_stdout = True
                    i += 2
                    continue
                return False
            if name in {
                "--output-file",
                "--append-output",
                "--directory-prefix",
            }:
                return False
            i += 1
            continue
        if t == "-" or not t.startswith("-"):
            i += 1
            continue
        opts = t[1:]
        j = 0
        while j < len(opts):
            c = opts[j]
            if c == "O":
                rest = opts[j + 1 :]
                if rest:
                    if _curl_wget_is_stdout_target(rest):
                        has_stdout = True
                        j = len(opts)
                        break
                    return False
                if i + 1 < len(tokens) and _curl_wget_is_stdout_target(tokens[i + 1]):
                    has_stdout = True
                    i += 1
                    j = len(opts)
                    break
                return False
            # -o 日志、-a 追加日志、-P 目录前缀：都会写本地
            if c in {"o", "a", "P"}:
                return False
            j += 1
        i += 1
    return has_stdout


def _is_safe_curl(tokens: list[str]) -> bool:
    """curl 默认打到 stdout，可放行；写本地文件或 -K/--config 外置配置需确认。"""
    write_long = {
        "--output",
        "--remote-name",
        "--remote-name-all",
        "--output-dir",
        "--cookie-jar",
        "--dump-header",
        "--trace",
        "--trace-ascii",
        "--stderr",
        "--config",  # 配置文件可含 output，内容不可见
    }
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t.startswith("--"):
            name, eq, val = t.partition("=")
            if name in write_long:
                if name == "--output":
                    if eq and _curl_wget_is_stdout_target(val):
                        i += 1
                        continue
                    if not eq and i + 1 < len(tokens) and _curl_wget_is_stdout_target(tokens[i + 1]):
                        i += 2
                        continue
                return False
            i += 1
            continue
        if t == "-" or not t.startswith("-"):
            i += 1
            continue
        # 短选项簇：-sLo / -of / -OJ / -c / -D / -K
        opts = t[1:]
        j = 0
        while j < len(opts):
            c = opts[j]
            if c == "O":
                return False
            # -c cookie-jar、-D dump-header、-K/--config：写文件或外置配置
            if c in {"c", "D", "K"}:
                return False
            if c == "o":
                rest = opts[j + 1 :]
                if rest:
                    if _curl_wget_is_stdout_target(rest):
                        j = len(opts)
                        break
                    return False
                if i + 1 < len(tokens) and _curl_wget_is_stdout_target(tokens[i + 1]):
                    i += 1
                    j = len(opts)
                    break
                return False
            j += 1
        i += 1
    return True


def _is_safe_curl_wget(tokens: list[str]) -> bool:
    base = _command_base(tokens[0])
    if base == "wget":
        return _is_safe_wget(tokens)
    return _is_safe_curl(tokens)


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
    return True


def _is_safe_python(tokens: list[str]) -> bool:
    """允许 python script.py / python -m pytest；不允许 python -c。"""
    if not tokens:
        return False
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t == "-c":
            return False
        if t == "-m":
            if i + 1 >= len(tokens):
                return False
            mod = tokens[i + 1]
            if mod in _PYTHON_SAFE_MODULES:
                return True
            root = mod.split(".", 1)[0]
            return root in {m.split(".", 1)[0] for m in _PYTHON_SAFE_MODULES}
        if t == "-":
            return False
        if t.startswith("-"):
            i += 1
            continue
        return True
    return False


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
    if base in {"find"}:
        joined = " ".join(tokens[1:]).lower()
        if re.search(r"(^|\s)-(delete|exec|execdir)(\s|$)", joined):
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
    if _REDIRECT_LEFT.search(stripped):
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
    # 规范化会去掉引号再空格拼接，可能把带空格的脚本拆碎后误判为安全。
    # 因此原文与规范化结果都必须可放行才直接放行（deny 仍两侧检查，保留 r\m 等规范化）。
    if is_allowlisted_command(text) and is_allowlisted_command(raw):
        return ShellDecision(True, False, "")
    return ShellDecision(True, True, f"该命令可能有破坏性，需要确认: {text}")

"""第五轮回归：BUG-46/47/48/49（sed e/-f、构建工具、curl/wget 写文件、proxy_headers）。"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from lingshu.safety import inspect_shell


# --- BUG-46：GNU sed e/E 与 -f 需确认 ---


def test_bug46_sed_exec_and_file_need_confirm() -> None:
    for cmd in [
        "sed '1e rm -rf victim' f",
        "sed -e 'e id' f",
        "sed -e 'E id' f",
        "sed -f script.sed f",
        "sed --file script.sed f",
        "sed --file=script.sed f",
        "sed --file=- f",
        "sed -f- f",  # 从 stdin 读脚本，内容不可见
        "sed -nf script.sed",
        "sed 's/foo/bar/e' f",
        "sed 's/foo/rm -rf x/e' f",  # 引号内带空格的 s///e（规范化拆碎后也不得放行）
        'sed "s/foo/rm -rf x/e" f',
        "sed -i d keep.txt",  # 原有：原地编辑仍需确认
    ]:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert result.needs_confirm, f"expected confirm: {cmd}"


def test_bug46_safe_sed_still_passes() -> None:
    for cmd in [
        "sed 's/foo/bar/' f",
        "sed -n '1,5p' f",
        "sed -E 's/a+/b/' f",
        "sed -e 's/foo/bar/' f",
        "sed 's/foo bar/baz/' f",  # 引号内空格的安全替换仍放行
    ]:
        result = inspect_shell(cmd)
        assert result.allowed and not result.needs_confirm, cmd


# --- BUG-47：make/gmake/mvn/gradle/gradlew 默认需确认 ---


def test_bug47_build_tools_need_confirm() -> None:
    for cmd in [
        "make clean",
        "make -f Evil.mk victim",
        "make test",
        "gmake all",
        "gradle clean",
        "gradlew assembleDebug",
        "mvn clean",
        "mvn test",
    ]:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert result.needs_confirm, f"expected confirm: {cmd}"


# --- BUG-48：curl/wget 写本地文件需确认 ---


def test_bug48_curl_wget_write_need_confirm() -> None:
    for cmd in [
        "curl -o f http://example.com/",
        "curl --output f http://example.com/",
        "curl --output=f http://example.com/",
        "curl -O http://example.com/a.txt",
        "curl -of http://example.com",
        "curl -sLo f http://example.com",
        "curl -OJ http://example.com/a",
        "wget -O f http://example.com/",
        "wget -Of http://example.com",
        "wget --output-document f http://example.com/",
        "wget --output-document=f http://example.com/",
    ]:
        result = inspect_shell(cmd)
        assert result.allowed, cmd
        assert result.needs_confirm, f"expected confirm: {cmd}"


def test_bug48_curl_wget_readonly_still_pass() -> None:
    for cmd in [
        "curl https://example.com",
        "curl -sI https://example.com",
        "wget --spider https://example.com",
        "wget -O- http://example.com",  # stdout，可放行
        "wget -q -O - https://example.com",
    ]:
        result = inspect_shell(cmd)
        assert result.allowed and not result.needs_confirm, cmd


# --- BUG-49：未开 TRUST_PROXY 时 uvicorn 不启用 proxy_headers ---


def test_bug49_uvicorn_proxy_headers_follow_trust_proxy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LINGSHU_SECRET_KEY", "x" * 32)
    monkeypatch.chdir(tmp_path)

    captured: dict[str, object] = {}

    def fake_run(app, **kwargs):
        captured.update(kwargs)
        captured["app"] = app

    with patch("uvicorn.run", fake_run):
        from lingshu.cli import cloud_cmd

        monkeypatch.delenv("LINGSHU_TRUST_PROXY", raising=False)
        cloud_cmd(
            host="127.0.0.1",
            port=17999,
            data_dir=tmp_path / "cloud-off",
            mock=True,
            no_sandbox=True,
        )
        assert captured.get("proxy_headers") is False

        captured.clear()
        monkeypatch.setenv("LINGSHU_TRUST_PROXY", "1")
        cloud_cmd(
            host="127.0.0.1",
            port=17998,
            data_dir=tmp_path / "cloud-on",
            mock=True,
            no_sandbox=True,
        )
        assert captured.get("proxy_headers") is True


# --- 抽查：此前已修复项未改坏 ---


def test_round5_previous_safety_holds() -> None:
    for cmd in [
        "$(echo cm0= | base64 -d) -rf victim",
        "eval $(echo cm0gLXJmIHZpY3RpbQ== | base64 -d)",
        "python3 -c \"__import__('os').remove('keep.txt')\"",
        "node -e \"require('fs').writeFileSync('keep.txt','')\"",
        "install /dev/null f.txt",
        "sed -i d keep.txt",
        ":>keep.txt",
        "tar --remove-files -cf /dev/null victim",
        "bash script.sh",
        "git checkout -f .",
        "env -S 'rm -rf sub'",
        "env FOO=1 rm -rf sub",
        r"r\m -rf sub",
    ]:
        result = inspect_shell(cmd)
        assert result.allowed and result.needs_confirm, cmd
    for cmd in [
        "rm -rf /",
        "rm -rf ~",
        "env -S 'rm -rf /'",
        "env -S 'rm -rf ~'",
        r"r\m -rf /",
        r"r\m -rf ~",
    ]:
        assert not inspect_shell(cmd).allowed, cmd
    for cmd in [
        "pytest",
        "git commit -m 'msg'",
        "npm install",
        "npm run build",
        "python script.py",
        "ls",
    ]:
        result = inspect_shell(cmd)
        assert result.allowed and not result.needs_confirm, cmd

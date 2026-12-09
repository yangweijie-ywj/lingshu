"""测试密钥脱敏。"""

from lingshu.redact import redact_text, redact_tool_output


def test_redact_api_key():
    text = "这是我的 API Key: sk-proj-1234567890abcdef"
    redacted = redact_text(text)
    assert "sk-proj-" not in redacted
    assert "***" in redacted


def test_redact_bearer():
    text = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    redacted = redact_text(text)
    assert "eyJhbG" not in redacted
    assert "***" in redacted


def test_redact_ghp_token():
    text = "token=ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    redacted = redact_text(text)
    assert "ghp_" not in redacted
    assert "***" in redacted


def test_redact_url_password():
    text = "clone https://user:s3cret-pass@github.com/org/repo.git"
    redacted = redact_text(text)
    assert "s3cret-pass" not in redacted
    assert "https://user:***@github.com/org/repo.git" in redacted


def test_redact_tool_output_env_file():
    output = '{"ok": true, "content": "API_KEY=secret123"}'
    redacted = redact_tool_output(".env", output)
    assert "已脱敏" in redacted
    assert "secret123" not in redacted


def test_redact_tool_output_normal_file():
    output = '{"ok": true, "content": "hello world"}'
    redacted = redact_tool_output("foo.txt", output)
    assert "hello world" in redacted


def test_redact_does_not_blanket_filename_with_key():
    output = '{"ok": true, "content": "def keyboard():\\n    return 1\\n"}'
    redacted = redact_tool_output("keyboard.py", output)
    assert "keyboard" in redacted
    assert "已脱敏" not in redacted


def test_redact_aws_and_github_pat():
    text = "AWS_SECRET_ACCESS_KEY=abcdEFGHijklMNOPqrstUVWX1234567890 && github_pat_11AAAA_abcdefghijklmnopqrstuv"
    redacted = redact_text(text)
    assert "abcdEFGH" not in redacted
    assert "github_pat_" not in redacted


def test_redact_redis_empty_user():
    text = "url=redis://:s3cret@localhost:6379/0"
    redacted = redact_text(text)
    assert "s3cret" not in redacted
    assert "redis://:***@" in redacted

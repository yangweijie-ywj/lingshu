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


def test_redact_tool_output_env_file():
    output = '{"ok": true, "content": "API_KEY=secret123"}'
    redacted = redact_tool_output(".env", output)
    assert "已脱敏" in redacted
    assert "secret123" not in redacted


def test_redact_tool_output_normal_file():
    output = '{"ok": true, "content": "hello world"}'
    redacted = redact_tool_output("foo.txt", output)
    assert "hello world" in redacted

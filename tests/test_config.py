"""测试配置加载。"""

from pathlib import Path
import tempfile
import os

from lingshu.config import load_settings


def test_load_defaults():
    settings = load_settings()
    assert settings.model == "gpt-4o"
    assert settings.base_url == "https://api.openai.com/v1"
    assert settings.max_iterations == 20
    assert settings.confirm_shell is True


def test_env_overrides():
    os.environ["LINGSHU_MODEL"] = "test-model"
    os.environ["LINGSHU_BASE_URL"] = "http://localhost:8000"
    settings = load_settings()
    assert settings.model == "test-model"
    assert settings.base_url == "http://localhost:8000"
    del os.environ["LINGSHU_MODEL"]
    del os.environ["LINGSHU_BASE_URL"]


def test_workdir():
    with tempfile.TemporaryDirectory() as tmpdir:
        settings = load_settings(workdir=tmpdir)
        assert settings.workdir == Path(tmpdir).resolve()


def test_masked_key():
    settings = load_settings(api_key="sk-proj-1234567890abcdef")
    masked = settings.masked_key()
    assert masked.startswith("sk-p")
    assert masked.endswith("cdef")
    assert "1234567890" not in masked

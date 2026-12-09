"""配对连接 URI 与载荷。"""

from __future__ import annotations

import pytest

from lingshu.connection import build_pair_uri, connection_payload, parse_pair_uri


def test_build_and_parse_roundtrip() -> None:
    uri = build_pair_uri(host="192.168.1.8", port=17820, invite="ab12cd")
    assert uri.startswith("lingshu://pair?")
    parsed = parse_pair_uri(uri)
    assert parsed == {"host": "192.168.1.8", "port": 17820, "invite": "AB12CD"}


def test_parse_json_payload() -> None:
    parsed = parse_pair_uri('{"host":"127.0.0.1","port":17820,"invite":"zz99aa"}')
    assert parsed["host"] == "127.0.0.1"
    assert parsed["invite"] == "ZZ99AA"


def test_parse_rejects_unknown() -> None:
    with pytest.raises(ValueError):
        parse_pair_uri("https://example.com")


def test_parse_rejects_non_numeric_port() -> None:
    with pytest.raises(ValueError, match="端口无效"):
        parse_pair_uri("lingshu://pair?host=10.0.0.1&port=abc&invite=AB12CD")


def test_parse_strips_fragment() -> None:
    parsed = parse_pair_uri("lingshu://pair?host=10.0.0.1&port=17820&invite=AB12CD#FRAG")
    assert parsed["invite"] == "AB12CD"


def test_connection_payload_fields() -> None:
    payload = connection_payload(
        host="10.0.0.2",
        port=17820,
        invite="HELLO1",
        workdir="/tmp/demo",
        model="mock",
        device_count=1,
    )
    assert payload["invite"] == "HELLO1"
    assert payload["pair_uri"] == build_pair_uri(host="10.0.0.2", port=17820, invite="HELLO1")
    assert payload["phone_control_enabled"] is True

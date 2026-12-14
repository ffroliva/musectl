import json

from musectl.adapters.noise import wire_trace
from musectl.adapters.noise.wire_trace import shape


def test_shape_keeps_key_names_and_types_and_never_a_value() -> None:
    value = {
        "token": "s3cret-token",
        "count": 3,
        "ratio": 0.5,
        "ok": True,
        "gone": None,
        "inner": {"title": "Main", "ids": ["abc", "def"]},
        "rows": [{"id": "x1", "n": 1}, {"id": "x2", "n": 2}],
    }
    reduced = shape(value)
    assert reduced == {
        "token": "str",
        "count": "int",
        "ratio": "float",
        "ok": "bool",
        "gone": "null",
        "inner": {"title": "str", "ids": ["str"]},
        "rows": [{"id": "str", "n": "int"}],
    }
    text = json.dumps(reduced)
    for secret in ("s3cret-token", "Main", "abc", "x1"):
        assert secret not in text


def test_shape_of_an_empty_list_and_of_a_deep_value_is_bounded() -> None:
    assert shape({"a": []}) == {"a": []}
    deep: object = "leaf"
    for _ in range(20):
        deep = {"k": deep}
    assert "leaf" not in json.dumps(shape(deep))


def test_lines_carry_direction_route_status_and_shape_only() -> None:
    lines: list[str] = []
    wire_trace.use(lines.append)
    try:
        wire_trace.request("GET", "/chat/history", {"session_id": "secret-id"})
        wire_trace.response("/chat/history", 200, b'{"title":"Private","n":1}')
        wire_trace.response("/fs/raw", 200, b"\x00\x01binary")
    finally:
        wire_trace.use(None)
    assert lines == [
        '-> GET /chat/history {"session_id":"str"}',
        '<- 200 /chat/history {"n":"int","title":"str"}',
        "<- 200 /fs/raw (not JSON, 8 bytes)",
    ]


def test_nothing_is_written_when_tracing_is_off() -> None:
    wire_trace.use(None)
    wire_trace.request("GET", "/x", {"a": 1})
    wire_trace.response("/x", 200, b"{}")

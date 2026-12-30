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


def _trace(body: bytes, *, binary: bool = False) -> list[str]:
    lines: list[str] = []
    wire_trace.use(lines.append)
    try:
        if binary:
            wire_trace.response("/x", 200, body, binary=True)
        else:
            wire_trace.response("/x", 200, body)
    finally:
        wire_trace.use(None)
    return lines


def test_a_binary_route_prints_a_size_and_never_parses_the_body() -> None:
    assert _trace(b'{"title":"Private"}', binary=True) == [
        "<- 200 /x (binary, 19 bytes)"
    ]


def test_odd_key_names_are_not_printed() -> None:
    text = "".join(_trace(b'{"my-secret-title":1,"sk-abc123":"x","ok_1":2}'))
    assert "my-secret-title" not in text
    assert "sk-abc123" not in text
    assert '"<key>"' in text
    assert "ok_1" in text


def test_a_deeply_nested_body_does_not_fail_the_request() -> None:
    assert _trace(b"[" * 100_000) == ["<- 200 /x (not JSON, 100000 bytes)"]


def test_key_names_outside_ascii_are_not_printed() -> None:
    assert shape({"café_name": 1, "ok_key": 2}) == {"<key>": "int", "ok_key": "int"}


def test_the_approvals_reply_shows_its_size_and_no_key_name() -> None:
    lines: list[str] = []
    wire_trace.use(lines.append)
    try:
        wire_trace.response("/approvals", 200, b'{"payload":{"private_name":1}}')
    finally:
        wire_trace.use(None)
    assert lines == ["<- 200 /approvals (30 bytes, not shown)"]

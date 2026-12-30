"""``--debug-wire``: one stderr line per Noise request and response, shapes only.

A line carries the direction, verb, route, status and the JSON body reduced to key names and
value types. A value, token, query value, cookie or text never reaches a line.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping

_MAX_DEPTH = 8
_PRIVATE_KEYS = "/approvals"  # its payload can hold private text as key names
_SCHEMA_KEY = re.compile(r"[A-Za-z_]\w{0,39}", re.ASCII)
_sink: Callable[[str], None] | None = None


def use(sink: Callable[[str], None] | None) -> None:
    """Send the trace lines to ``sink``; ``None`` turns tracing off."""
    global _sink  # one process-wide switch, set by the CLI
    _sink = sink


def _key(name: object) -> str:
    text = str(name)
    return text if _SCHEMA_KEY.fullmatch(text) else "<key>"


def shape(value: object, depth: int = 0) -> object:
    """The key and type tree of a JSON value; never a value."""
    if depth > _MAX_DEPTH:
        return "..."
    if isinstance(value, Mapping):
        return {_key(k): shape(v, depth + 1) for k, v in sorted(value.items())}
    if isinstance(value, list):
        seen = {json.dumps(shape(item, depth + 1), sort_keys=True) for item in value}
        return [json.loads(item) for item in sorted(seen)]
    if value is None:
        return "null"
    return {bool: "bool", int: "int", float: "float", str: "str"}.get(
        type(value), "other"
    )


def _dump(value: object) -> str:
    return json.dumps(shape(value), separators=(",", ":"), sort_keys=True)


def request(verb: str, path: str, params: Mapping[str, object] | None) -> None:
    if _sink is not None:
        body = "" if params is None else " " + _dump(params)
        _sink(f"-> {verb} {path.partition('?')[0]}{body}")


def response(
    path: str, status: int | str, body: bytes, *, binary: bool = False
) -> None:
    if _sink is None:
        return
    route = path.partition("?")[0]
    if route == _PRIVATE_KEYS:
        detail = f"({len(body)} bytes, not shown)"
    else:
        detail = f"(binary, {len(body)} bytes)" if binary else _json_detail(body)
    _sink(f"<- {status} {route} {detail}")


def _json_detail(body: bytes) -> str:
    try:
        return _dump(json.loads(body))
    except (ValueError, RecursionError):
        return f"(not JSON, {len(body)} bytes)"

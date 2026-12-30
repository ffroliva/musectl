from __future__ import annotations

import asyncio

import pytest

from musectl.domain.library import LibraryView, SignedUrl, WorkspaceFile, WorkspacePath
from musectl.domain.problem import MuseProblem, RequestFailed
from tests.noise.test_gateway import _counting_gateway
from tests.pacing import quiet_pacer

_SPACES_PATH = "/spaces/v2?include_constructing=true"


def test_raw_path_is_url_encoded(fake_hatch) -> None:
    fake_hatch.received.clear()
    path = WorkspacePath.parse("workspace/a b.txt")
    fake_hatch.routes[("POST", "/fs/stat")] = lambda _: (
        200,
        b'{"ok":true,"result":{"kind":"file","path":"workspace/a b.txt","size":3,"modified_ms":0,"read_only":false}}',
    )
    fake_hatch.routes[("GET", "/fs/raw/workspace/a%20b.txt")] = lambda _: (200, b"abc")

    assert (
        asyncio.run(
            _counting_gateway(fake_hatch, quiet_pacer()).read_bytes(
                WorkspaceFile(path), 3
            )
        )
        == b"abc"
    )


def test_stat_size_mismatch_is_capture_failed(fake_hatch) -> None:
    fake_hatch.received.clear()
    fake_hatch.routes[("POST", "/fs/stat")] = lambda _: (
        200,
        b'{"ok":true,"result":{"kind":"file","path":"a.txt","size":4,"modified_ms":0,"read_only":false}}',
    )
    fake_hatch.routes[("GET", "/fs/raw/a.txt")] = lambda _: (200, b"abc")
    operation = _counting_gateway(fake_hatch, quiet_pacer()).read_bytes(
        WorkspaceFile(WorkspacePath.parse("a.txt")), 10
    )
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(operation)
    assert raised.value.problem.type.endswith("#capture-failed")


def test_file_over_max_bytes_is_refused_before_raw(fake_hatch) -> None:
    fake_hatch.received.clear()
    fake_hatch.routes[("POST", "/fs/stat")] = lambda _: (
        200,
        b'{"ok":true,"result":{"kind":"file","path":"big.bin","size":4,"modified_ms":0,"read_only":false}}',
    )
    operation = _counting_gateway(fake_hatch, quiet_pacer()).read_bytes(
        WorkspaceFile(WorkspacePath.parse("big.bin")), 3
    )
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(operation)
    assert raised.value.problem.type.endswith("#invalid-input")
    assert not any("/fs/raw/" in request.path for request in fake_hatch.received)


def test_signed_url_reference_is_refused(fake_hatch) -> None:
    fake_hatch.received.clear()
    ref = SignedUrl.parse("https://cdn.test/file?token=secret", frozenset({"cdn.test"}))
    operation = _counting_gateway(fake_hatch, quiet_pacer()).read_bytes(ref, 10)
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(operation)
    assert raised.value.problem.type.endswith("#invalid-input")
    assert raised.value.problem.detail == "file reference is not supported"
    assert fake_hatch.received == []


def test_spaces_use_the_read_only_list_route(fake_hatch) -> None:
    fake_hatch.received.clear()
    fake_hatch.routes[("GET", _SPACES_PATH)] = lambda _: (
        200,
        b'{"spaces":[]}',
    )
    page = asyncio.run(
        _counting_gateway(fake_hatch, quiet_pacer()).list_library(
            LibraryView.SPACES, 20, 0
        )
    )
    assert page.items == ()
    assert fake_hatch.received[-1].path == _SPACES_PATH


def test_spaces_malformed_reply_matches_library_problem_type(fake_hatch) -> None:
    fake_hatch.routes[("GET", _SPACES_PATH)] = lambda _: (200, b"{")
    fake_hatch.routes[("POST", "/fs/library")] = lambda _: (200, b"{")
    spaces_gateway = _counting_gateway(fake_hatch, quiet_pacer())
    library_gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def spaces_in_session():
        async with spaces_gateway.session():
            return await spaces_gateway.list_library(LibraryView.SPACES, 20, 0)

    async def library_in_session():
        async with library_gateway.session():
            return await library_gateway.list_library(LibraryView.IMAGES, 20, 0)

    spaces_operation = spaces_in_session()
    library_operation = library_in_session()
    with pytest.raises(MuseProblem) as spaces_error:
        asyncio.run(spaces_operation)
    with pytest.raises(MuseProblem) as library_error:
        asyncio.run(library_operation)
    assert isinstance(spaces_error.value, RequestFailed)
    assert isinstance(library_error.value, RequestFailed)
    assert spaces_error.value.problem.type == library_error.value.problem.type


def test_recovery_list_reads_use_only_read_routes_without_stream_or_mutation(
    fake_hatch,
):
    import json
    import os
    from pathlib import Path

    from musectl.adapters import telemetry_upload
    from musectl.adapters.noise.mapping import Effect
    from musectl.adapters.noise.rpc import ROUTES
    from tests.noise.test_conversation_json import _history, _list, _session

    home = Path(os.environ["MUSECTL_HOME"])
    assert telemetry_upload.consent_at(home) is None
    for name in ("sessions", "history"):
        route = ROUTES[name]
        assert route.effect is Effect.READ
        assert not route.stream
        assert not route.binary

    sessions = ("GET", "/api/session/list")
    history = (
        "GET",
        "/chat/history?limit=500&max_bytes=4000000&transcript_mode=messages",
    )
    fake_hatch.received.clear()
    fake_hatch.routes[sessions] = lambda _: (
        200,
        json.dumps(_list(_session(is_primary=True))).encode(),
    )
    fake_hatch.routes[history] = lambda _: (200, json.dumps(_history()).encode())
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    assert len(asyncio.run(gateway.list_conversations(20))) == 1
    assert asyncio.run(gateway.transcript(None, 500)).messages == ()
    assert [(req.verb, req.path) for req in fake_hatch.received] == [sessions, history]
    assert telemetry_upload.consent_at(home) is None
    assert not (home / telemetry_upload.CONSENT_FILE).exists()

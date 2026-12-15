from __future__ import annotations

import asyncio

import pytest

from musectl.domain.library import LibraryView, SignedUrl, WorkspaceFile, WorkspacePath
from musectl.domain.problem import MuseProblem
from tests.noise.test_gateway import _counting_gateway
from tests.pacing import quiet_pacer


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


def test_signed_url_host_not_allowed_is_refused(fake_hatch) -> None:
    fake_hatch.received.clear()
    ref = SignedUrl.parse("https://cdn.test/file?token=secret", frozenset({"cdn.test"}))
    operation = _counting_gateway(fake_hatch, quiet_pacer()).read_bytes(ref, 10)
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(operation)
    assert raised.value.problem.type.endswith("#invalid-input")
    assert fake_hatch.received == []


def test_spaces_use_the_read_only_list_route(fake_hatch) -> None:
    fake_hatch.received.clear()
    fake_hatch.routes[("GET", "/spaces/v2?include_constructing")] = lambda _: (
        200,
        b'{"spaces":[]}',
    )
    page = asyncio.run(
        _counting_gateway(fake_hatch, quiet_pacer()).list_library(
            LibraryView.SPACES, 20, 0
        )
    )
    assert page.items == ()
    assert fake_hatch.received[-1].path == "/spaces/v2?include_constructing"

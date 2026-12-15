from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path

from musectl.adapters.output import FolderOutput
from musectl.cli import Deps, run
from tests.conftest import FakeGateway
from tests.fake_library import FakeLibrary
from tests.memory_history import MemoryHistory


def _deps(tmp_path: Path, port: FakeLibrary) -> Deps:
    return Deps(
        FakeGateway(),
        nullcontext,
        MemoryHistory(),
        library=port,
        folder=lambda path, overwrite: FolderOutput(path, overwrite),
    )


def test_library_list_no_match_is_empty_success(tmp_path: Path, capsys) -> None:
    port = FakeLibrary()

    assert run(["library", "list", "--json"], _deps(tmp_path, port)) == 0
    assert json.loads(capsys.readouterr().out) == {"items": []}


def test_invalid_library_and_file_inputs_open_no_session(
    tmp_path: Path, capsys
) -> None:
    port = FakeLibrary()
    deps = _deps(tmp_path, port)

    assert run(["library", "list", "--view", "podcasts"], deps) == 2
    capsys.readouterr()
    assert run(["library", "get", "space-id", "--view", "spaces"], deps) == 2
    capsys.readouterr()
    assert run(["library", "list", "--ext", "bad!"], deps) == 2
    capsys.readouterr()
    assert run(["files", "ls", "../private"], deps) == 2
    capsys.readouterr()
    assert port.sessions == 0

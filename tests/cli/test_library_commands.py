from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path

import pytest

from musectl.adapters.output import FolderOutput
from musectl.cli import Deps, run
from tests.conftest import FakeGateway
from tests.fake_library import FakeLibrary
from tests.memory_history import MemoryHistory

_FILE_A = "a.txt"
_FILE_B = "b.txt"
_STAT_CALL = "stat"
_RAW_CALL = "raw"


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
    assert json.loads(capsys.readouterr().out) == {"items": [], "truncated": False}


def test_library_list_reports_truncation_in_json_and_text(
    tmp_path: Path, capsys
) -> None:
    from musectl.domain.library import LibraryPage

    class TruncatedLibrary(FakeLibrary):
        async def list_library(self, view, limit, offset):
            return LibraryPage((), True, 1, 1)

    port = TruncatedLibrary()
    deps = _deps(tmp_path, port)
    assert run(["library", "list", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == {"items": [], "truncated": True}
    run(["library", "list"], deps)
    assert "more entries were not searched" in capsys.readouterr().out.lower()


def test_files_ls_slash_lists_workspace_root(tmp_path: Path, capsys) -> None:
    from tests.fake_library import item

    port = FakeLibrary([item(_FILE_A)])
    assert run(["files", "ls", "/"], _deps(tmp_path, port)) == 0
    assert "file a.txt" in capsys.readouterr().out


def test_files_ls_sanitizes_displayed_paths(tmp_path: Path, capsys) -> None:
    from tests.fake_library import item

    port = FakeLibrary([item("a\u202eb.txt")])
    assert run(["files", "ls"], _deps(tmp_path, port)) == 0
    assert "\u202e" not in capsys.readouterr().out


def test_files_get_stats_each_file_once(tmp_path: Path, capsys) -> None:
    from musectl.domain.library import MediaRef, WorkspaceFile
    from tests.fake_library import item

    class CallLoggingLibrary(FakeLibrary):
        async def stat(self, path):
            self.calls.append((_STAT_CALL, path.text))
            return await super().stat(path)

        async def read_bytes(self, ref: MediaRef, max_bytes: int) -> bytes:
            assert isinstance(ref, WorkspaceFile)
            await self.stat(ref.path)
            self.calls.append((_RAW_CALL, ref.path.text))
            return await super().read_bytes(ref, max_bytes)

    port = CallLoggingLibrary([item(_FILE_A), item(_FILE_B)])
    assert (
        run(
            ["files", "get", _FILE_A, _FILE_B, "-o", str(tmp_path / "out")],
            _deps(tmp_path, port),
        )
        == 0
    )
    capsys.readouterr()
    assert [
        (call[0], call[1]) for call in port.calls if call[0] in {_STAT_CALL, _RAW_CALL}
    ] == [
        (_STAT_CALL, _FILE_A),
        (_RAW_CALL, _FILE_A),
        (_STAT_CALL, _FILE_B),
        (_RAW_CALL, _FILE_B),
    ]


@pytest.mark.parametrize("command", ["files", "library"])
def test_get_json_reports_conflicts_and_leaves_them_untouched(
    command: str, tmp_path: Path, capsys
) -> None:
    from musectl.domain.library import LibraryView
    from tests.fake_library import item

    name = _FILE_A
    port = FakeLibrary([item(name, view=LibraryView.DOCUMENTS)], {name: b"new"})
    output = tmp_path / "out"
    output.mkdir()
    (output / "a-18b7cb09.txt").write_bytes(b"old")
    argv = (
        ["files", "get", name]
        if command == "files"
        else ["library", "get", name, "--view", "documents"]
    )
    argv.extend(["-o", str(output), "--json"])
    assert run(argv, _deps(tmp_path, port)) == 0
    assert json.loads(capsys.readouterr().out) == {
        "saved": [],
        "skipped": [],
        "conflicts": ["a-18b7cb09.txt"],
    }
    assert (output / "a-18b7cb09.txt").read_bytes() == b"old"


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

"""``musectl mcp setup``: merge only, one backup, atomic write, a corrupt file refused."""

from __future__ import annotations

import json
import os
import stat
import sys
import tomllib
from pathlib import Path

import pytest

from musectl.domain.problem import MuseProblem
from musectl.mcp import setup

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _config_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every client configuration resolves under ``tmp_path``, never the real one."""
    for name in (
        "APPDATA",
        "LOCALAPPDATA",
        "USERPROFILE",
        "HOME",
        "XDG_CONFIG_HOME",
        "CODEX_HOME",
    ):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    return tmp_path


@pytest.mark.parametrize("target", setup.TARGETS)
def test_config_paths_stay_under_the_test_folder(target: str, tmp_path: Path) -> None:
    assert setup.config_path(target).is_relative_to(tmp_path)


def test_codex_config_is_config_toml_in_codex_home(tmp_path: Path) -> None:
    assert setup.config_path("codex") == tmp_path / "codex_home" / "config.toml"


def test_codex_home_defaults_to_dot_codex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CODEX_HOME")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert setup.config_path("codex") == tmp_path / ".codex" / "config.toml"


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ("win32", "appdata/Claude/claude_desktop_config.json"),
        (
            "darwin",
            "home/Library/Application Support/Claude/claude_desktop_config.json",
        ),
        ("linux", "xdg_config_home/Claude/claude_desktop_config.json"),
    ],
)
def test_claude_desktop_config_per_platform(
    platform: str, expected: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    assert setup.config_path("claude-desktop") == tmp_path / expected


@pytest.mark.parametrize(
    ("folders", "expected"),
    [
        (("Claude-Data/claude_pzs8sxrjxfjjc", "Packages/Claude_pzs8sxrjxfjjc"), True),
        (("Claude-Data", "Packages/Claude_pzs8sxrjxfjjc"), False),
        (("Claude-Data/claude_pzs8sxrjxfjjc", "Packages"), False),
    ],
    ids=["newer-store-build", "older-store-build", "removed-store-build"],
)
def test_a_newer_store_build_of_claude_desktop_has_its_own_folder(
    folders: tuple[str, ...],
    expected: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    for folder in folders:
        (tmp_path / "localappdata" / folder).mkdir(parents=True)
    store = tmp_path / "localappdata" / "Claude-Data" / "claude_pzs8sxrjxfjjc"
    classic = tmp_path / "appdata" / "Claude"

    folder = setup.config_path("claude-desktop").parent
    assert folder == (store if expected else classic)


def test_missing_appdata_on_windows_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("APPDATA")
    with pytest.raises(MuseProblem, match="APPDATA"):
        setup.config_path("claude-desktop")


def test_new_json_config_gets_only_the_entry() -> None:
    path, changed = setup.apply("claude-desktop")
    assert changed
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "mcpServers": {"musectl": setup.claude_desktop_entry()}
    }
    assert not path.with_name(path.name + ".musectl-backup").exists()


def test_json_merge_keeps_other_content_and_backs_up_once() -> None:
    path = setup.config_path("claude-desktop")
    path.parent.mkdir(parents=True)
    original = '﻿{"theme": "dark", "mcpServers": {"other": {"command": "x"}}}'
    path.write_text(original, encoding="utf-8")

    assert setup.apply("claude-desktop") == (path, True)
    merged = json.loads(path.read_text(encoding="utf-8"))
    assert merged == {
        "theme": "dark",
        "mcpServers": {
            "other": {"command": "x"},
            "musectl": setup.claude_desktop_entry(),
        },
    }
    backup = path.with_name(path.name + ".musectl-backup")
    assert backup.read_text(encoding="utf-8") == original

    # A later merge keeps the first, pristine backup.
    path.write_text('{"mcpServers": {}}', encoding="utf-8")
    setup.apply("claude-desktop")
    assert backup.read_text(encoding="utf-8") == original
    assert _listing(path.parent) == [path.name, backup.name]


@pytest.mark.parametrize("target", setup.TARGETS)
def test_an_existing_entry_is_left_untouched(target: str) -> None:
    path = setup.config_path(target)
    path.parent.mkdir(parents=True)
    own = (
        '[mcp_servers.musectl]\ncommand = "musectl"\n'
        if target == "codex"
        else '{"mcpServers": {"musectl": {"command": "musectl"}}}'
    )
    path.write_text(own, encoding="utf-8")
    assert setup.apply(target) == (path, False)
    assert path.read_text(encoding="utf-8") == own
    assert not path.with_name(path.name + ".musectl-backup").exists()


@pytest.mark.parametrize(
    ("target", "text"),
    [
        ("claude-desktop", "{not json"),
        ("claude-desktop", "[]"),
        ("claude-desktop", '{"mcpServers": []}'),
        ("codex", "not = [toml"),
        ("codex", "mcp_servers = 3"),
        # Appending a table after an inline table would make the file invalid.
        ("codex", 'mcp_servers = { other = { command = "x" } }'),
    ],
)
def test_a_config_that_cannot_be_merged_is_refused_and_unchanged(
    target: str, text: str
) -> None:
    path = setup.config_path(target)
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(MuseProblem) as caught:
        setup.apply(target)
    assert caught.value.problem.type.endswith("#invalid-input")
    assert path.read_text(encoding="utf-8") == text
    assert not path.with_name(path.name + ".musectl-backup").exists()


@pytest.mark.parametrize("target", setup.TARGETS)
def test_a_config_that_is_not_utf8_is_refused(target: str) -> None:
    path = setup.config_path(target)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(MuseProblem, match="UTF-8"):
        setup.apply(target)


def test_a_config_that_cannot_be_read_is_refused() -> None:
    setup.config_path("codex").mkdir(parents=True)  # a folder where the file belongs
    with pytest.raises(MuseProblem, match="cannot be read"):
        setup.apply("codex")


def test_codex_merge_appends_the_table_and_keeps_the_rest() -> None:
    path = setup.config_path("codex")
    path.parent.mkdir(parents=True)
    original = 'model = "x"\n\n[mcp_servers.other]\ncommand = "y"'
    path.write_text(original, encoding="utf-8")

    assert setup.apply("codex") == (path, True)
    text = path.read_text(encoding="utf-8")
    assert text.startswith(original)
    assert tomllib.loads(text) == {
        "model": "x",
        "mcp_servers": {"other": {"command": "y"}, "musectl": setup.SERVER_ENTRY},
    }


def test_new_codex_config_gets_only_the_table() -> None:
    path, changed = setup.apply("codex")
    assert changed
    assert tomllib.loads(path.read_text(encoding="utf-8")) == {
        "mcp_servers": {"musectl": setup.SERVER_ENTRY}
    }


def test_the_entry_runs_the_published_package_with_uvx() -> None:
    assert setup.SERVER_ENTRY == {"command": "uvx", "args": ["musectl", "mcp", "run"]}


def test_the_plugins_and_the_docs_carry_the_same_entry() -> None:
    def server(path: str) -> dict[str, object]:
        servers = json.loads((ROOT / path).read_text(encoding="utf-8"))["mcpServers"]
        return servers["musectl"]

    codex = json.loads(
        (ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
    )["mcpServers"]
    # Codex substitutes no ``${user_config...}``: its server file must carry none.
    assert server(codex) == setup.SERVER_ENTRY
    claude = server("plugins/musectl/.mcp.json")
    assert {key: claude[key] for key in setup.SERVER_ENTRY} == setup.SERVER_ENTRY
    docs = (ROOT / "docs" / "MCP.md").read_text(encoding="utf-8")
    documented = {
        **setup.SERVER_ENTRY,
        "args": [
            *setup.SERVER_ENTRY["args"],
            "--root",
            "<home>/Documents/musectl-output",
        ],
    }
    assert json.dumps({"musectl": documented}).strip("{}") in docs
    assert (
        '[mcp_servers.musectl]\ncommand = "uvx"\nargs = ["musectl", "mcp", "run"]'
        in docs
    )


def _listing(folder: Path) -> list[str]:
    return sorted(entry.name for entry in folder.iterdir())


def _config(text: str = '{"theme": "dark"}') -> Path:
    path = setup.config_path("claude-desktop")
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    return path


def _fail_replace_onto(suffix: str, monkeypatch: pytest.MonkeyPatch) -> None:
    replace = os.replace

    def failing(source: str | Path, target: str | Path) -> None:
        if str(target).endswith(suffix):
            raise OSError(28, "No space left on device")
        replace(source, target)

    monkeypatch.setattr(os, "replace", failing)


def test_a_failed_write_is_a_problem_and_leaves_no_temporary_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _config()
    path.chmod(0o400)  # Windows cannot delete a read-only temporary file
    _fail_replace_onto(".json", monkeypatch)
    with pytest.raises(MuseProblem, match="cannot be written") as caught:
        setup.apply("claude-desktop")
    path.chmod(0o600)
    assert caught.value.problem.type.endswith("#invalid-input")
    assert caught.value.problem.exit_code == 2
    assert path.read_text(encoding="utf-8") == '{"theme": "dark"}'
    assert _listing(path.parent) == [path.name, path.name + ".musectl-backup"]


def test_a_failed_backup_leaves_the_config_and_no_partial_backup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _config()
    _fail_replace_onto(".musectl-backup", monkeypatch)
    with pytest.raises(MuseProblem, match="cannot be written"):
        setup.apply("claude-desktop")
    assert path.read_text(encoding="utf-8") == '{"theme": "dark"}'
    assert _listing(path.parent) == [path.name]


@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX permissions")
def test_the_config_and_its_backup_keep_the_permission_bits() -> None:
    path = _config()
    path.chmod(0o600)
    setup.apply("claude-desktop")
    backup = path.with_name(path.name + ".musectl-backup")
    assert [stat.S_IMODE(p.stat().st_mode) for p in (path, backup)] == [0o600] * 2


def test_a_symlinked_config_stays_a_symlink(tmp_path: Path) -> None:
    real = tmp_path / "dotfiles" / "claude.json"
    real.parent.mkdir()
    real.write_text("{}", encoding="utf-8")
    path = setup.config_path("claude-desktop")
    path.parent.mkdir(parents=True)
    try:
        path.symlink_to(real)
    except OSError:
        pytest.skip("this platform does not allow symbolic links")

    assert setup.apply("claude-desktop") == (path, True)

    assert path.is_symlink()
    assert "musectl" in json.loads(real.read_text(encoding="utf-8"))["mcpServers"]
    assert _listing(real.parent) == [real.name]


def test_claude_desktop_gets_an_absolute_root_under_documents() -> None:
    path, _ = setup.apply("claude-desktop")
    entry = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["musectl"]
    root = Path.home() / "Documents" / "musectl-output"
    assert root.is_absolute()
    assert entry == {
        "command": "uvx",
        "args": ["musectl", "mcp", "run", "--root", str(root)],
    }


def test_non_ascii_text_is_written_as_text() -> None:
    path = _config('{"name": "Café ☕"}')
    setup.apply("claude-desktop")
    assert '"Café ☕"' in path.read_text(encoding="utf-8")


def test_a_lone_surrogate_stays_an_escape() -> None:
    path = _config('{"name": "\\ud800"}')
    assert setup.apply("claude-desktop") == (path, True)
    assert json.loads(path.read_text(encoding="utf-8"))["name"] == "\ud800"

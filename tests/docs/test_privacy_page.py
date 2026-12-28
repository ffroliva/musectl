"""Checks for docs/PRIVACY.md accuracy and the site's third-party resources."""

from __future__ import annotations

import argparse
import ast
import functools
import http.server
import os
import re
import shlex
import shutil
import socketserver
import tempfile
import threading
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path
from typing import cast, get_args
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Browser, Request

from musectl.adapters.history_sqlite import SqliteHistory, history_policy
from musectl.adapters.lock import FileLock
from musectl.adapters.session_store import SessionStore
from musectl.adapters.telemetry_sqlite import SqliteTelemetry
from musectl.cli import build_parser
from musectl.domain.history import PromptPolicy, RunOutcome, RunStart, prompt_hash
from musectl.domain.media import MediaKind
from musectl.domain.problem import MuseProblem
from musectl.domain.settings import SETTINGS
from musectl.domain.telemetry import TelemetryEvent

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "musectl"
DOCS = ROOT / "docs"
PRIVACY_MD = DOCS / "PRIVACY.md"
WEBSITE = ROOT / "website"
MKDOCS_YML = WEBSITE / "mkdocs.yml"

_FENCE = re.compile(r"^[ \t]*```([^\n]*)\n(.*?)^[ \t]*```", re.MULTILINE | re.DOTALL)
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_SHELL_FENCES = {"", "sh", "bash", "shell", "console", "powershell"}
_RESOURCE_ATTRS: dict[str, tuple[str, ...]] = {
    "audio": ("src",),
    "embed": ("src",),
    "iframe": ("src",),
    "img": ("src", "srcset"),
    "input": ("src",),
    "object": ("data",),
    "script": ("src",),
    "source": ("src", "srcset"),
    "track": ("src",),
    "video": ("src", "poster", "data-poster"),
}
# The one third-party tag the site carries: Cloudflare Web Analytics.
_BEACON_SRC = "https://static.cloudflareinsights.com/beacon.min.js"
_BEACON_TAG: dict[str, str | None] = {
    "type": "module",
    "src": _BEACON_SRC,
    "data-cf-beacon": '{"token": "d894697066694ef7b98ebad4f9e9224a"}',
}
_BEACON_HOSTS = {"static.cloudflareinsights.com", "cloudflareinsights.com"}


def _code_env_vars() -> set[str]:
    """Return every environment variable name read via os.environ/os.getenv in src/."""
    found: set[str] = set()
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
                and (
                    (
                        node.func.attr == "getenv"
                        and isinstance(node.func.value, ast.Name)
                        and node.func.value.id == "os"
                    )
                    or (
                        node.func.attr == "get"
                        and isinstance(node.func.value, ast.Attribute)
                        and node.func.value.attr == "environ"
                    )
                )
            ):
                found.add(node.args[0].value)
            elif (
                isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Attribute)
                and node.value.attr == "environ"
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)
            ):
                found.add(node.slice.value)
    # The settings table names its variables, so no literal read shows them.
    return found | set(SETTINGS)


def _walk_parser(
    parser: argparse.ArgumentParser, path: tuple[str, ...] = ()
) -> Iterator[tuple[tuple[str, ...], argparse.ArgumentParser]]:
    yield path, parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from _walk_parser(child, (*path, name))


def _parser_surface() -> tuple[set[tuple[str, ...]], set[str]]:
    """Return valid command paths and long option strings defined by build_parser()."""
    parser = build_parser()
    command_paths: set[tuple[str, ...]] = {("documentation",)}
    options: set[str] = set()
    for path, subparser in _walk_parser(parser):
        if path:
            command_paths.add(path)
        for action in subparser._actions:
            for opt in action.option_strings:
                if opt.startswith("--"):
                    options.add(opt)
    return command_paths, options


def _parses(parser: argparse.ArgumentParser, argv: list[str]) -> bool:
    if argv[:1] == ["documentation"]:
        argv = ["docs", *argv[1:]]
    try:
        parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code in (0, None)
    except Exception:  # noqa: BLE001 - argparse custom usage error
        return False
    return True


def _find_unknown_references(markdown: str) -> list[str]:
    """Return any env var, MUSECTL_HISTORY value, command or option not in the code."""
    errors: list[str] = []
    known_envs = _code_env_vars()
    known_history_values = set(get_args(PromptPolicy))
    command_paths, known_options = _parser_surface()
    parser = build_parser()

    # 1. Environment variables: any MUSECTL_* token or shell env assignment.
    mentioned_envs = set(re.findall(r"\bMUSECTL_[A-Z0-9_]+\b", markdown))
    for language, body in _FENCE.findall(markdown):
        if language.strip().lower() not in _SHELL_FENCES:
            continue
        for m in re.finditer(
            r"(?:^\s*export\s+|^\s*\$env:)([A-Z][A-Z0-9_]*)\s*=", body, re.MULTILINE
        ):
            mentioned_envs.add(m.group(1))
    for var in sorted(mentioned_envs - known_envs):
        errors.append(f"unknown environment variable: {var}")

    # 2. MUSECTL_HISTORY values from assignments and the policy table.
    history_values: set[str] = set()
    for m in re.finditer(r"(?:MUSECTL_HISTORY\s*=\s*[\"']?)([A-Za-z0-9_-]+)", markdown):
        history_values.add(m.group(1))
    table_match = re.search(
        r"^\| Value \| Writes `history\.db` \|.*?\n\|[-| ]+\|\n((?:\|[^\n]+\n)+)",
        markdown,
        re.MULTILINE,
    )
    if table_match:
        for line in table_match.group(1).splitlines():
            first_cell = line.strip().strip("|").split("|")[0].strip().strip("`")
            if first_cell:
                history_values.add(first_cell)
    for val in sorted(history_values - known_history_values):
        errors.append(f"unknown MUSECTL_HISTORY value: {val}")

    # 3. Shell-fence command lines starting with musectl / mctl.
    for language, body in _FENCE.findall(markdown):
        if language.strip().lower() not in _SHELL_FENCES:
            continue
        for raw_line in re.sub(r"[\\`]\r?\n", " ", body).splitlines():
            line = re.sub(r"^\s*(\$ |PS> )?(uv run )?", "", raw_line).strip()
            if not re.match(r"^(musectl|mctl)(\s|$)", line):
                continue
            words = shlex.split(line, comments=True)[1:]
            if not _parses(parser, words):
                errors.append(f"unparseable shell command: {line}")

    # 4. Inline code commands and --options.
    prose = _FENCE.sub("", markdown)
    top_groups = {path[0] for path in command_paths}
    for span in _INLINE_CODE.findall(prose):
        stripped = span.strip()
        # Check every --option token in inline code.
        for opt in re.findall(r"(?<![\w-])(--[a-z][a-z0-9-]*)(?![\w-])", stripped):
            if opt not in known_options:
                errors.append(f"unknown option: {opt}")
        # Check musectl / mctl commands and bare subcommand references.
        try:
            tokens = shlex.split(stripped)
        except ValueError:
            continue
        if not tokens:
            continue
        if tokens[0] in {"musectl", "mctl"}:
            argv = tokens[1:]
        elif tokens[0] in top_groups and len(tokens) >= 2:
            argv = tokens
        else:
            continue
        if not argv:
            continue
        if tuple(argv) not in command_paths and not _parses(parser, argv):
            errors.append(f"unknown command: {stripped}")

    # 5. Any --option inside shell fences as well.
    for language, body in _FENCE.findall(markdown):
        if language.strip().lower() not in _SHELL_FENCES:
            continue
        for opt in re.findall(r"(?<![\w-])(--[a-z][a-z0-9-]*)(?![\w-])", body):
            if opt not in known_options:
                errors.append(f"unknown option in fence: {opt}")

    return errors


def test_privacy_page_only_names_real_settings_env_vars_and_commands() -> None:
    markdown = PRIVACY_MD.read_text(encoding="utf-8")
    assert markdown.startswith("# Privacy\n")
    assert markdown.isascii()
    assert _code_env_vars() == {
        "MUSECTL_ENV_FILE",
        "MUSECTL_HOME",
        "MUSECTL_PROFILE",
        "MUSECTL_MAX_GENERATIONS",
        "MUSECTL_NO_SPEND",
        "MUSECTL_HISTORY",
        "MUSECTL_MCP_SPEND",
        "MUSECTL_TELEMETRY",
        "MUSECTL_TRANSPORT",
        "DO_NOT_TRACK",
        "CI",  # stops the weekly upload and its notice
        "APPDATA",  # these three locate the client configuration of ``mcp setup``
        "XDG_CONFIG_HOME",
        "CODEX_HOME",
    }
    for name in (
        "MUSECTL_MCP_SPEND",
        "MUSECTL_TELEMETRY",
        "DO_NOT_TRACK",
        "APPDATA",
        "XDG_CONFIG_HOME",
        "CODEX_HOME",
    ):
        assert name in markdown
    assert ".musectl-backup" in markdown
    assert "MUSECTL_HOME" in markdown
    assert "MUSECTL_HISTORY" in markdown
    assert "telemetry.db" in markdown
    assert "telemetry.off" in markdown
    assert "telemetry.consent" in markdown
    assert "musectl-telemetry.ffroliva.workers.dev" in markdown
    assert _find_unknown_references(markdown) == []

    # The endpoint's retention is stated, and the page never claims nothing reaches the maintainers.
    assert "country" in markdown
    assert "63 days" in markdown
    assert "\n`musectl` sends nothing to the `musectl` maintainers" not in markdown
    offline = markdown.split("make no network requests:\n\n", 1)[1].split("\n\n", 1)[0]
    assert "- `musectl auth logout`" in offline.splitlines()
    # Only CLI commands upload (tests/cli/test_telemetry_recording.py covers the MCP side).
    flat = " ".join(markdown.split())
    assert "Only CLI commands show the notice and start an upload" in flat
    assert (
        "MCP tool calls are counted but never show the notice or start an upload"
        in flat
    )

    # Check mkdocs setting referenced by the page matches website/mkdocs.yml.
    mkdocs_yml = MKDOCS_YML.read_text(encoding="utf-8")
    assert "font: false" in mkdocs_yml
    assert "analytics:" not in mkdocs_yml


# The upload needs `musectl telemetry on` everywhere: no page may describe another rule.
_STALE_UPLOAD = re.compile(
    r"\bin the (?:EU|EEA)\b|\bin (?:this|your) region\b|\bwhere consent\b|\bthe region is\b",
    re.IGNORECASE,
)


def _current_pages() -> dict[str, str]:
    """Pages that describe today's behaviour; released notes and live records do not."""
    pages = [
        ROOT / name
        for name in ("README.md", "DISCLAIMER.md", "KNOWN_ISSUES.md", "SECURITY.md")
    ]
    pages += [
        path
        for path in DOCS.rglob("*.md")
        if not path.name.startswith("LIVE_VERIFICATION_")
    ]
    pages += [ROOT / "llms.txt", DOCS / "llms.txt"]
    pages += [*(ROOT / "plugins").rglob("*.md"), *(ROOT / "skills").rglob("*.md")]
    pages += (ROOT / "website" / "overrides").rglob("*.html")
    found = {
        path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in pages
        if path.is_file()
    }
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = changelog.split("## [Unreleased]", 1)[1].split("\n## [", 1)[0]
    found["CHANGELOG.md [Unreleased]"] = unreleased
    return found


def test_no_current_page_calls_the_upload_opt_out_or_region_based() -> None:
    from musectl.adapters.telemetry_upload import NOTICE_TEXT

    pages = {**_current_pages(), "the notice": NOTICE_TEXT}
    stale = [
        f"{name}: {match.group()}"
        for name, text in pages.items()
        for match in _STALE_UPLOAD.finditer(" ".join(text.split()))
    ]
    assert stale == []

    privacy = " ".join(pages["docs/PRIVACY.md"].split())
    assert "Nothing is sent until `musectl telemetry on` has been run" in privacy
    assert "cannot be deleted for one installation" in privacy


def test_the_stale_upload_pattern_matches_only_the_old_rule() -> None:
    for current in (
        "including one where `musectl telemetry on` was run outside the EU/EEA",
        "the EU AI Act",
    ):
        assert _STALE_UPLOAD.search(current) is None, current
    for stale in (
        "in the EU/EEA, only with consent",
        "In your region nothing is sent",
        "consent needed in this region",
        "where consent to the weekly upload is required",
        "where consent is required",
        "The region is read from the time zone",
        "a time zone in the EU/EEA",
    ):
        assert _STALE_UPLOAD.search(stale), stale


def test_website_banner_is_scanned_and_says_the_report_needs_telemetry_on() -> None:
    pages = _current_pages()
    assert "website/overrides/main.html" in pages
    banner = " ".join(pages["website/overrides/main.html"].split())
    assert (
        "a weekly report of usage counters, sent only after <code>musectl telemetry on</code>"
        in banner
    )


def test_website_privacy_section_names_hatch_gateway() -> None:
    from musectl.adapters.noise.connection import Endpoint

    html = (WEBSITE / "overrides" / "main.html").read_text(encoding="utf-8")
    section = html.split('id="your-data"', 1)[1].split("</section>", 1)[0]
    flat = " ".join(section.split())
    assert "opens only <code>https://muse.ai</code>" not in flat
    assert "https://muse.ai" in flat
    assert Endpoint().host in flat


def test_privacy_disable_section_says_on_records_consent() -> None:
    markdown = PRIVACY_MD.read_text(encoding="utf-8")
    section = markdown.split("\n### Inspecting and disabling local telemetry\n", 1)[1]
    flat = " ".join(section.split("\n## ", 1)[0].split())
    assert "`musectl telemetry on` also records consent to the weekly upload" in flat


def test_privacy_reference_checker_rejects_invented_items() -> None:
    fake_doc = (
        "Set `MUSECTL_CLOUD_SYNC=0` or `MUSECTL_HISTORY=encrypt`.\n"
        "Run `musectl history export` or pass `--no-history`.\n"
        "```sh\nmusectl auth revoke\n```\n"
    )
    found = _find_unknown_references(fake_doc)
    assert any("MUSECTL_CLOUD_SYNC" in err for err in found)
    assert any("encrypt" in err for err in found)
    assert any("musectl history export" in err for err in found)
    assert any("--no-history" in err for err in found)
    assert any("musectl auth revoke" in err for err in found)


def test_privacy_history_policy_table_matches_code_behaviour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    markdown = PRIVACY_MD.read_text(encoding="utf-8")
    table_match = re.search(
        r"^\| Value \| Writes `history\.db` \| Stores `prompt` and `detail` \| "
        r"Stores `prompt_sha256` and run metadata \|\n\|[-| ]+\|\n((?:\|[^\n]+\n)+)",
        markdown,
        re.MULTILINE,
    )
    assert table_match, "missing history policy table in docs/PRIVACY.md"

    documented: dict[str, tuple[bool, bool, bool]] = {}
    for line in table_match.group(1).splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        assert len(cells) == 4, line
        value = cells[0].strip("`")
        documented[value] = (
            cells[1].startswith("Yes"),
            cells[2].startswith("Yes"),
            cells[3].startswith("Yes"),
        )

    assert set(documented) == set(get_args(PromptPolicy))

    # Default, empty and invalid values match code.
    monkeypatch.delenv("MUSECTL_HISTORY", raising=False)
    assert history_policy() == "store"
    monkeypatch.setenv("MUSECTL_HISTORY", "")
    assert history_policy() == "store"
    monkeypatch.setenv("MUSECTL_HISTORY", "bogus")
    history = SqliteHistory(tmp_path / "bogus.db", history_policy())
    with pytest.raises(MuseProblem) as bad_exc:
        history.check()
    assert bad_exc.value.problem.exit_code == 2

    # Each documented policy behaves as the table claims.
    prompt_text = "privacy pinning prompt"
    for value, (writes_db, stores_prompt_and_detail, stores_meta) in documented.items():
        monkeypatch.setenv("MUSECTL_HISTORY", value)
        assert history_policy() == value
        db_path = tmp_path / value / "history.db"
        store = SqliteHistory(db_path, cast(PromptPolicy, value))
        run_id = store.start(RunStart("image t2i", MediaKind.IMAGE, prompt_text, "cli"))
        store.finish(
            run_id,
            RunOutcome(
                "ok",
                None,
                "extra detail",
                "out.webp",
                "webp",
                42,
                100,
                100,
                None,
                1.0,
                None,
                None,
            ),
        )
        assert db_path.exists() is writes_db
        records = store.runs(10, False)
        if not writes_db:
            assert run_id is None
            assert records == []
        else:
            assert len(records) == 1
            record = records[0]
            assert (record.prompt == prompt_text) is stores_prompt_and_detail
            assert (record.detail == "extra detail") is stores_prompt_and_detail
            if not stores_prompt_and_detail:
                assert record.prompt is None
                assert record.detail is None
            assert (record.prompt_sha256 == prompt_hash(prompt_text)) is stores_meta


def test_privacy_logout_order_matches_session_store_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    markdown = PRIVACY_MD.read_text(encoding="utf-8")
    section = markdown.split("\n## What `auth logout` removes\n", 1)[1].split(
        "\n## ", 1
    )[0]
    documented_order = [
        m.group(1) for m in re.finditer(r"^\d+\.\s+.*?`([^`]+)`", section, re.MULTILINE)
    ]
    assert documented_order == [
        "profile/",
        "session-*.tmp",
        "session.json",
        "profile_<name>/",
    ]
    assert "exit code 11 (`busy`)" in section

    # Pin actual deletion order in SessionStore.delete().
    store = SessionStore(tmp_path / "order")
    store.save({"cookies": []})
    # The persistent profile of an earlier release.
    (store.profile_dir / "Default").mkdir(parents=True)
    (store.profile_dir / "Cookies").write_text("c", encoding="utf-8")
    leftover = store.home / "session-leftover.tmp"
    leftover.write_text("{}", encoding="utf-8")

    events: list[str] = []
    real_rmtree = shutil.rmtree
    real_unlink = Path.unlink

    def spy_rmtree(path: object, *args: object, **kwargs: object) -> None:
        if Path(str(path)) == store.profile_dir:
            events.append("profile/")
        real_rmtree(str(path), *args, **kwargs)  # type: ignore[arg-type]

    def spy_unlink(self: Path, *args: object, **kwargs: object) -> None:
        if self.name.startswith("session-") and self.name.endswith(".tmp"):
            events.append("session-*.tmp")
        elif self == store.state_path:
            events.append("session.json")
        real_unlink(self, *args, **kwargs)  # type: ignore[arg-type]

    real_rmdir = Path.rmdir

    def spy_rmdir(self: Path) -> None:
        if self == store.home:
            events.append("profile_<name>/")
        real_rmdir(self)

    monkeypatch.setattr(shutil, "rmtree", spy_rmtree)
    monkeypatch.setattr(Path, "unlink", spy_unlink)
    monkeypatch.setattr(Path, "rmdir", spy_rmdir)

    # `auth logout` removes the session, then the folder that held it.
    store.remove_home()
    assert events == documented_order
    assert not store.home.exists()

    # If profile/ removal fails, exit 11 (busy) and session.json stays.
    held = SessionStore(tmp_path / "held")
    held.save({"cookies": []})
    (held.profile_dir / "Default").mkdir(parents=True)
    (held.profile_dir / "Cookies").write_text("c", encoding="utf-8")
    held_tmp = held.home / "session-partial.tmp"
    held_tmp.write_text("{}", encoding="utf-8")

    def fail_rmtree(path: object, *args: object, **kwargs: object) -> None:
        raise PermissionError("profile held")

    monkeypatch.setattr(shutil, "rmtree", fail_rmtree)
    monkeypatch.setattr(Path, "unlink", real_unlink)

    with pytest.raises(MuseProblem) as exc:
        held.delete()
    assert exc.value.problem.exit_code == 11
    assert held.state_path.exists()
    assert held_tmp.exists()


def test_privacy_permission_modes_and_output_options_match_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    markdown = PRIVACY_MD.read_text(encoding="utf-8")
    perms_section = markdown.split("\n### File permissions\n", 1)[1].split("\n## ", 1)[
        0
    ]
    assert "no effect" not in perms_section.lower()
    assert "does not modify" not in perms_section.lower()
    assert "acls" not in perms_section.lower()

    rows: dict[str, str] = {}
    for line in perms_section.splitlines():
        if not line.startswith("|") or line.startswith(("|---", "| Item ")):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 3:
            rows[cells[0]] = cells[1]

    home_key = next(k for k in rows if k.startswith("Home folder"))
    assert "`0700`" in rows[home_key]
    assert "`0700`" in rows["`musectl-profile-*/`"]
    assert "`0600`" in rows["`session.json`"]
    assert "`0600`" in rows["`history.db`"]
    assert "`0600`" in rows["`telemetry.db`"]
    assert "`0600`" in rows["`voices.json`"]
    assert "`0600`" in rows["`custom-voices.json`"]

    # Pin actual directory and file creation modes in code.
    mkdir_modes: dict[Path, int] = {}
    real_mkdir = Path.mkdir

    def spy_mkdir(
        self: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False
    ) -> None:
        mkdir_modes[self] = mode
        real_mkdir(self, mode=mode, parents=parents, exist_ok=exist_ok)

    open_modes: dict[Path, int] = {}
    real_open = os.open

    def spy_open(path: object, flags: int, mode: int = 0o777, **kwargs: int) -> int:
        open_modes[Path(os.fspath(path))] = mode  # type: ignore[arg-type]
        return real_open(path, flags, mode, **kwargs)  # type: ignore[arg-type]

    mkstemp_calls: list[Path] = []
    real_mkstemp = tempfile.mkstemp

    def spy_mkstemp(*args: object, **kwargs: object) -> tuple[int, str]:
        fd, name = real_mkstemp(*args, **kwargs)  # type: ignore[arg-type]
        mkstemp_calls.append(Path(name))
        return fd, name

    monkeypatch.setattr(Path, "mkdir", spy_mkdir)
    monkeypatch.setattr(os, "open", spy_open)
    monkeypatch.setattr(tempfile, "mkstemp", spy_mkstemp)

    os_mkdir_modes: dict[str, int] = {}
    real_os_mkdir = os.mkdir

    def spy_os_mkdir(path: str, mode: int = 0o777, **kwargs: int) -> None:
        os_mkdir_modes[os.path.basename(path)] = mode
        real_os_mkdir(path, mode, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "mkdir", spy_os_mkdir)

    store = SessionStore(tmp_path / "perm-home")
    with store.login_profile() as profile:
        assert os_mkdir_modes[profile.name] == 0o700
    store.save({"cookies": []})
    assert mkdir_modes[store.home] == 0o700
    assert any(
        p.parent == store.home and p.name.startswith("session-") for p in mkstemp_calls
    )

    db_path = tmp_path / "perm-hist" / "history.db"
    SqliteHistory(db_path, "store").start(
        RunStart("voice tts", MediaKind.AUDIO, "hello", "cli")
    )
    assert mkdir_modes[db_path.parent] == 0o700
    assert open_modes[db_path] == 0o600

    monkeypatch.delenv("MUSECTL_TELEMETRY", raising=False)
    monkeypatch.delenv("DO_NOT_TRACK", raising=False)
    telemetry_home = tmp_path / "perm-tel"
    SqliteTelemetry(telemetry_home).record(TelemetryEvent(command="credits"))
    assert mkdir_modes[telemetry_home] == 0o700
    assert open_modes[telemetry_home / "telemetry.db"] == 0o600

    from datetime import UTC, datetime

    from musectl.adapters.voice_store import JsonCustomVoiceStore, JsonVoiceStore
    from musectl.domain.voice import VoiceCatalog

    voices_home = tmp_path / "perm-voices"
    assert JsonVoiceStore(voices_home / "voices.json").save(
        VoiceCatalog(datetime.now(UTC), ())
    )
    JsonCustomVoiceStore(voices_home / "custom-voices.json").save(())
    assert mkdir_modes[voices_home] == 0o700
    assert {m for p, m in open_modes.items() if p.parent == voices_home} == {0o600}

    lock_path = tmp_path / "perm-lock" / "generate.lock"
    with FileLock(lock_path):
        pass
    assert mkdir_modes[lock_path.parent] == 0o700

    # Pin which commands accept --out vs --out-dir/--out-file.
    parser = build_parser()
    out_opts: dict[tuple[str, ...], set[str]] = {}
    for path, subparser in _walk_parser(parser):
        opts = {
            opt
            for action in subparser._actions
            for opt in action.option_strings
            if opt.startswith("--out")
        }
        if opts:
            out_opts[path] = opts
    assert out_opts == {
        ("voice", "tts"): {"--out-file", "--out-dir"},
        ("image", "t2i"): {"--out-file", "--out-dir", "--out"},
        ("image", "i2i"): {"--out-file", "--out-dir", "--out"},
        ("video", "t2v"): {"--out-file", "--out-dir"},
        ("video", "i2v"): {"--out-file", "--out-dir"},
        ("video", "r2v"): {"--out-file", "--out-dir"},
        ("feed", "show"): {"--out-file"},
        ("chat", "media"): {"--out"},
        ("library", "get"): {"--out"},
        ("files", "get"): {"--out"},
    }
    assert (
        "`musectl image t2i` and `musectl image i2i` accept `--out-dir` (or its alias `--out`)"
        in markdown
    )


def _is_external_url(url: str) -> bool:
    stripped = url.strip()
    return bool(re.match(r"^(https?:)?//", stripped, re.IGNORECASE))


class _ExternalResourceParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.external: list[tuple[str, str, str]] = []
        self.beacons = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "link":
            rel = (attr_map.get("rel") or "").lower().strip()
            href = attr_map.get("href") or ""
            if rel != "canonical" and _is_external_url(href):
                self.external.append((tag, f"rel={rel}", href))
            return
        if tag == "script" and attr_map == _BEACON_TAG:
            self.beacons += 1
            return
        for attr in _RESOURCE_ATTRS.get(tag, ()):
            value = attr_map.get(attr) or ""
            if not value:
                continue
            candidates = (
                [part.strip().split()[0] for part in value.split(",") if part.strip()]
                if attr == "srcset"
                else [value]
            )
            for candidate in candidates:
                if _is_external_url(candidate):
                    self.external.append((tag, attr, candidate))


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


class _ReusableServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    request_queue_size = 128  # Windows refuses what does not fit; a browser opens many
    allow_reuse_address = True


@pytest.fixture(scope="module")
def site_origin(built_site: Path) -> Iterator[str]:
    handler = functools.partial(_QuietHandler, directory=str(built_site))
    server = _ReusableServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_every_page_carries_the_analytics_tag_once(built_site: Path) -> None:
    pages = {
        path.relative_to(built_site).as_posix(): path
        for path in built_site.rglob("*.html")
    }
    assert {"index.html", "usage/index.html", "404.html"} <= set(pages)
    counts: dict[str, int] = {}
    for rel, path in pages.items():
        parser = _ExternalResourceParser()
        parser.feed(path.read_text(encoding="utf-8"))
        parser.close()
        counts[rel] = parser.beacons
    wrong = {rel: count for rel, count in counts.items() if count != 1}
    assert not wrong, f"pages without exactly one analytics tag: {wrong}"


def test_built_site_loads_no_other_third_party_resources(
    built_site: Path, browser: Browser, site_origin: str
) -> None:
    # 1. Static audit across every built HTML and CSS file.
    external_html: list[str] = []
    for html_file in sorted(built_site.rglob("*.html")):
        rel = html_file.relative_to(built_site).as_posix()
        parser = _ExternalResourceParser()
        parser.feed(html_file.read_text(encoding="utf-8"))
        parser.close()
        for tag, attr, url in parser.external:
            external_html.append(f"{rel}: <{tag} {attr}={url!r}>")
    assert not external_html, f"third-party resources in HTML: {external_html}"

    external_css: list[str] = []
    for css_file in sorted(built_site.rglob("*.css")):
        rel = css_file.relative_to(built_site).as_posix()
        css = css_file.read_text(encoding="utf-8")
        for match in re.finditer(
            r"url\s*\(\s*['\"]?(?:https?:|//)[^)]+\)|@import\s+[^;]+",
            css,
            re.IGNORECASE,
        ):
            external_css.append(f"{rel}: {match.group(0)}")
    assert not external_css, f"third-party resources in CSS: {external_css}"

    # 2. Runtime network and browser-storage audit in headless Chromium.
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    requests: list[str] = []

    def record(req: Request) -> None:
        requests.append(req.url)

    page.on("request", record)
    failed: list[str] = []
    page.on("requestfailed", lambda req: failed.append(req.url))
    try:
        resp = page.goto(f"{site_origin}/", wait_until="networkidle")
        assert resp is not None
        assert resp.status == 200
        # Check storage on initial page load before toggling the theme.
        assert context.cookies() == []
        assert page.evaluate("() => Object.keys(sessionStorage)") == []
        ls_before: dict[str, str] = page.evaluate(
            "() => Object.fromEntries(Object.entries(localStorage))"
        )
        assert ls_before, "expected Material palette key in localStorage on page load"
        assert all(key.endswith(".__palette") for key in ls_before), ls_before

        for path in ("/privacy/", "/usage/", "/voices/", "/security/"):
            resp = page.goto(f"{site_origin}{path}", wait_until="networkidle")
            assert resp is not None, path
            assert resp.status == 200, path
        page.goto(f"{site_origin}/", wait_until="networkidle")
        # Confirm home page section links to the privacy page and does not overclaim.
        section = page.locator("#your-data")
        section_text = (section.inner_text() or "").lower()
        assert "only to muse.ai" not in section_text
        assert "may load other hosts" in section_text
        link = page.locator("#your-data a")
        assert link.count() == 1
        href = link.get_attribute("href") or ""
        assert href == "privacy/" or href.endswith("/privacy/"), href

        page.locator("[data-nb-theme-toggle]").click()
        assert context.cookies() == []
        assert page.evaluate("() => Object.keys(sessionStorage)") == []
        ls_after: dict[str, str] = page.evaluate(
            "() => Object.fromEntries(Object.entries(localStorage))"
        )
        assert ls_after, "expected Material palette key in localStorage after toggle"
        assert all(key.endswith(".__palette") for key in ls_after), ls_after
        assert ls_after != ls_before, (ls_before, ls_after)
    finally:
        context.close()

    assert requests
    assert _BEACON_SRC in failed, "the browser fixture must block the analytics host"
    third_party = [
        url
        for url in requests
        if not url.startswith(site_origin)
        and not url.startswith(("data:", "blob:"))
        and urlsplit(url).hostname not in _BEACON_HOSTS
    ]
    assert not third_party, f"third-party requests made by site: {third_party}"


def test_no_page_claims_that_telemetry_is_never_uploaded() -> None:
    pages = [*ROOT.glob("*.md"), *DOCS.rglob("*.md"), *ROOT.glob("website/**/*.html")]
    claim = re.compile(
        r"never uploads?|not uploaded|no telemetry\b(?! other than)", re.IGNORECASE
    )
    stale = [
        f"{page.relative_to(ROOT)}: {line.strip()}"
        for page in pages
        for line in page.read_text(encoding="utf-8").splitlines()
        if claim.search(line)
    ]
    assert stale == []


def test_privacy_page_documents_feed_sync_request():
    markdown = PRIVACY_MD.read_text(encoding="utf-8")
    noise = markdown.split("### Noise transport", 1)[1].split(
        "### Browser transport", 1
    )[0]
    assert "musectl feed sync" in noise
    assert "GET /api/feed" in noise
    assert "timezone" in noise
    assert "--timezone" in noise
    assert "UTC" in noise
    assert "unless `--timezone` is given" in noise


def test_the_site_draws_every_diagram_without_another_server(
    browser: Browser, site_origin: str
) -> None:
    page = browser.new_page()
    hosts: set[str | None] = set()
    page.on("request", lambda request: hosts.add(urlsplit(request.url).hostname))
    try:
        page.goto(f"{site_origin}/architecture/")
        page.wait_for_function(
            "() => document.querySelector('pre.diagram')"
            " && !document.querySelector('pre.diagram:not(:has(> svg))')"
        )
        assert "Syntax error" not in page.locator("article").inner_text()
    finally:
        page.close()
    assert hosts <= {urlsplit(site_origin).hostname, "static.cloudflareinsights.com"}


def test_a_page_without_a_diagram_does_not_load_the_library(
    browser: Browser, site_origin: str
) -> None:
    page = browser.new_page()
    urls: list[str] = []
    page.on("request", lambda request: urls.append(request.url))
    try:
        page.goto(f"{site_origin}/problems/", wait_until="load")
    finally:
        page.close()
    assert not [url for url in urls if "mermaid" in url]


def test_a_diagram_is_drawn_on_the_next_visit_after_a_lost_download(
    browser: Browser, site_origin: str
) -> None:
    page = browser.new_page()
    drawn = "() => document.querySelector('pre.diagram > svg')"
    try:
        page.route("**/mermaid.min.js", lambda route: route.abort())
        with page.expect_event("requestfailed"):
            page.goto(f"{site_origin}/architecture/")
        page.unroute("**/mermaid.min.js")
        page.locator("a[href$='problems/']").first.evaluate("link => link.click()")
        page.wait_for_url("**/problems/**")
        page.locator("a[href$='architecture/']").first.evaluate("link => link.click()")
        page.wait_for_url("**/architecture/")
        page.wait_for_function(drawn, timeout=8000)
    finally:
        page.close()

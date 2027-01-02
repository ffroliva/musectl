"""``musectl mcp setup``: add the musectl server to an MCP client's configuration.

Merge only: the other settings keep their values, and an existing ``musectl`` entry
is left untouched, however it was written. A JSON file is written back with two-space
indentation, so its layout, line endings and byte order mark can change. The first write over an existing file keeps a copy as
``<name>.musectl-backup``, and later runs never replace that copy. Both writes are atomic, and
a symlinked file stays a symlink. A file that cannot be read, parsed or written is refused and
never changed.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from musectl.domain.problem import MuseProblem, invalid_input

SERVER_NAME = "musectl"
SERVER_ENTRY: dict[str, Any] = {"command": "uvx", "args": ["musectl", "mcp", "run"]}
TARGETS = ("claude-desktop", "codex")


def claude_desktop_entry() -> dict[str, Any]:
    """The entry with an absolute ``--root``: Claude Desktop can start the server in ``/``
    or a system folder, where the default root under the working directory would land."""
    root = Path.home() / "Documents" / "musectl-output"
    return {**SERVER_ENTRY, "args": [*SERVER_ENTRY["args"], "--root", str(root)]}


_CODEX_TABLE = (
    f"[mcp_servers.{SERVER_NAME}]\n"
    f"command = {json.dumps(SERVER_ENTRY['command'])}\n"
    f"args = {json.dumps(SERVER_ENTRY['args'])}\n"
)


def config_path(target: str) -> Path:
    """The target client's configuration file on this system."""
    if target == "codex":
        return (
            Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
        )
    if sys.platform == "win32":
        # The newer Microsoft Store builds read a folder of their own, which can outlive
        # them. Windows keeps the package folder only while the build is installed.
        if local := os.environ.get("LOCALAPPDATA"):
            store = Path(local) / "Claude-Data" / "claude_pzs8sxrjxfjjc"
            package = Path(local) / "Packages" / "Claude_pzs8sxrjxfjjc"
            if store.is_dir() and package.is_dir():
                return store / "claude_desktop_config.json"
        appdata = os.environ.get("APPDATA")
        if not appdata:
            raise invalid_input("APPDATA is not set, so the Claude folder is unknown.")
        root = Path(appdata)
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "Claude" / "claude_desktop_config.json"


def _refuse(path: Path, reason: str) -> MuseProblem:
    return invalid_input(
        f"{path} {reason}; it was left unchanged. Fix it, or add the musectl entry by hand."
    )


def _servers(config: object, key: str, path: Path) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise _refuse(path, "does not hold an object at its root")
    servers = cast("dict[str, Any]", config).setdefault(key, {})
    if not isinstance(servers, dict):
        raise _refuse(path, f"has a {key!r} that is not a table of servers")
    return cast("dict[str, Any]", servers)


def _merge_json(text: str, path: Path) -> str | None:
    try:
        config: object = json.loads(text) if text.strip() else {}
    except ValueError as exc:
        raise _refuse(path, f"is not valid JSON ({exc})") from exc
    servers = _servers(config, "mcpServers", path)
    if SERVER_NAME in servers:
        return None
    servers[SERVER_NAME] = claude_desktop_entry()
    merged = json.dumps(config, indent=2, ensure_ascii=False)
    try:
        merged.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate can only be written as an escape
        merged = json.dumps(config, indent=2)
    return merged + "\n"


def _merge_toml(text: str, path: Path) -> str | None:
    try:
        config = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise _refuse(path, f"is not valid TOML ({exc})") from exc
    if SERVER_NAME in _servers(config, "mcp_servers", path):
        return None
    # No TOML writer in the standard library: append the table as text and parse it back.
    merged = (text.rstrip("\n") + "\n\n" if text.strip() else "") + _CODEX_TABLE
    try:
        tomllib.loads(merged)
    except tomllib.TOMLDecodeError as exc:
        raise _refuse(path, "cannot take a new [mcp_servers] table") from exc
    return merged


_MERGE: dict[str, Callable[[str, Path], str | None]] = {
    "claude-desktop": _merge_json,
    "codex": _merge_toml,
}


def _write_atomic(path: Path, data: bytes, mode_from: Path | None) -> None:
    """Replace ``path`` in one step; a failure leaves no partial and no temporary file."""
    descriptor, name = tempfile.mkstemp(
        dir=path.parent, prefix=f"{path.name}.", suffix=".musectl-tmp"
    )
    tmp = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        if mode_from is not None:
            shutil.copymode(mode_from, tmp)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.chmod(0o600)  # Windows cannot delete a read-only file
            tmp.unlink()


def apply(target: str) -> tuple[Path, bool]:
    """Ensure the target's configuration has the musectl entry; return the file and whether
    it changed."""
    path = config_path(target)
    existing = path.exists()
    try:
        # utf-8-sig: PowerShell writes a byte order mark.
        text = path.read_text(encoding="utf-8-sig") if existing else ""
    except UnicodeDecodeError as exc:
        raise _refuse(path, "is not UTF-8 text") from exc
    except OSError as exc:
        raise _refuse(path, f"cannot be read ({exc.strerror})") from exc
    merged = _MERGE[target](text, path)
    if merged is None:
        return path, False
    backup = path.with_name(path.name + ".musectl-backup")
    try:
        real = Path(os.path.realpath(path))  # write through a symlink, never over it
        real.parent.mkdir(parents=True, exist_ok=True)
        if (
            existing and not backup.exists()
        ):  # the first backup is the original; keep it
            _write_atomic(backup, real.read_bytes(), real)
        data = merged.replace("\n", os.linesep).encode("utf-8")
        _write_atomic(real, data, real if existing else None)
    except OSError as exc:
        raise _refuse(path, f"cannot be written ({exc.strerror})") from exc
    return path, True

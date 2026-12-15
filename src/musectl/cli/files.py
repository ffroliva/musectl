"""List and download files from the Muse workspace."""

from __future__ import annotations

import argparse
from pathlib import Path

from musectl.application import library as use_cases
from musectl.application.ports import FolderPort, LibraryPort
from musectl.cli import Deps, Result, transport_source
from musectl.cli.library import _saved
from musectl.domain.library import (
    EntryKind,
    LibraryItem,
    LibraryView,
    WorkspaceFile,
    WorkspacePath,
)
from musectl.domain.problem import invalid_input
from musectl.domain.transport import Capability, Transport, engines_for


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    group = sub.add_parser("files", help="list and download workspace files")
    commands = group.add_subparsers(dest="files_command", required=True)
    listing = commands.add_parser("ls", help="list a workspace folder")
    listing.add_argument(
        "path", nargs="?", default="", help="workspace folder (default: root)"
    )
    listing.add_argument("--json", action="store_true", help="print JSON")
    listing.set_defaults(handler=_list)
    get = commands.add_parser("get", help="download workspace files")
    get.add_argument("path", nargs="+", help="workspace file path")
    get.add_argument(
        "-o",
        "--out",
        type=Path,
        default=Path("musectl-output"),
        help="download folder (default: musectl-output)",
    )
    get.add_argument(
        "--overwrite", action="store_true", help="replace files with different content"
    )
    get.add_argument("--json", action="store_true", help="print JSON")
    get.set_defaults(handler=_get)


def _port(deps: Deps) -> LibraryPort:
    engines_for(
        Capability.LIST_FOLDER, Transport(deps.transport), source=transport_source(deps)
    )
    if deps.library is None:
        raise invalid_input("the Noise workspace adapter is not available")
    return deps.library


def _folder(deps: Deps, path: Path, overwrite: bool) -> FolderPort:
    if deps.folder is None:
        raise invalid_input("the download folder adapter is not available")
    output = deps.folder(path, overwrite)
    output.check()
    return output


async def _list(args: argparse.Namespace, deps: Deps) -> Result:
    path = WorkspacePath.ROOT if not args.path else WorkspacePath.parse(args.path)
    entries = await _port(deps).list_folder(path)
    rows = [
        {
            "path": entry.path.text,
            "kind": entry.kind.value,
            "size": entry.size,
            "modified_at": entry.modified_at.isoformat() if entry.modified_at else None,
            "read_only": entry.read_only,
        }
        for entry in entries
    ]
    text = "\n".join(f"{row['kind']} {row['path']}" for row in rows) or "No files."
    return Result({"files": rows}, text, transport="noise")


async def _get(args: argparse.Namespace, deps: Deps) -> Result:
    paths = [WorkspacePath.parse(value) for value in args.path]
    port = _port(deps)
    folder = _folder(deps, args.out, args.overwrite)
    items: list[LibraryItem] = []
    async with port.session():
        for path in dict.fromkeys(paths):
            entry = await port.stat(path)
            if entry.kind is not EntryKind.FILE:
                raise invalid_input(f"{path.text!r} is not a file")
            items.append(
                LibraryItem(
                    path.text,
                    LibraryView.FILES,
                    path.name,
                    entry.modified_at,
                    entry.size,
                    None,
                    WorkspaceFile(path),
                )
            )
        report = await use_cases.save_items(port, items, folder)
    return _saved(report, "workspace files")

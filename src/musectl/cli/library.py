"""Read and save items from a Muse library view."""

from __future__ import annotations

import argparse
from pathlib import Path

from musectl.application import library as use_cases
from musectl.application.ports import FolderPort, LibraryPort
from musectl.cli import Deps, Result, transport_source
from musectl.domain.library import LibraryItem, LibraryView, WorkspaceFile
from musectl.domain.media_filter import MediaFilter
from musectl.domain.problem import invalid_input
from musectl.domain.terminal import terminal_safe
from musectl.domain.transport import Capability, Transport, engines_for

_VIEWS = tuple(view.value for view in LibraryView if view is not LibraryView.FILES)


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    group = sub.add_parser("library", help="list and download library items")
    commands = group.add_subparsers(dest="library_command", required=True)
    listing = commands.add_parser("list", help="list items in a library view")
    listing.add_argument(
        "--view",
        choices=_VIEWS,
        default="images",
        help="library view (default: images)",
    )
    listing.add_argument(
        "--ext",
        action="append",
        default=[],
        help="include only this extension; repeatable",
    )
    listing.add_argument(
        "--limit", type=int, default=20, help="maximum number of matches (1 to 200)"
    )
    listing.add_argument("--json", action="store_true", help="print JSON")
    listing.set_defaults(handler=_list)
    get = commands.add_parser("get", help="download library items by id")
    get.add_argument("id", nargs="+", help="library item id")
    get.add_argument(
        "--view",
        choices=_VIEWS,
        default="images",
        help="library view (default: images)",
    )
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
        Capability.LIST_LIBRARY,
        Transport(deps.transport),
        source=transport_source(deps),
    )
    if deps.library is None:
        raise invalid_input("the Noise library adapter is not available")
    return deps.library


def _folder(deps: Deps, path: Path, overwrite: bool) -> FolderPort:
    if deps.folder is None:
        raise invalid_input("the download folder adapter is not available")
    return deps.folder(path, overwrite)


def _view(value: str) -> LibraryView:
    try:
        view = LibraryView(value)
    except ValueError:
        raise invalid_input(f"view must be one of {', '.join(_VIEWS)}") from None
    if view is LibraryView.FILES:
        raise invalid_input(f"view must be one of {', '.join(_VIEWS)}")
    if view is LibraryView.PODCASTS:
        raise invalid_input("podcast listing is not available")
    return view


async def _list(args: argparse.Namespace, deps: Deps) -> Result:
    view = _view(args.view)
    filters = MediaFilter.parse((), args.ext)
    result = await use_cases.list_items(_port(deps), view, args.limit, filters)
    items = [_item_data(item) for item in result.items]
    return Result(
        {"items": items, "truncated": result.truncated},
        "\n".join(_item_text(item) for item in items)
        + ("\n" if items else "")
        + ("More entries were not searched." if result.truncated else "")
        if items or result.truncated
        else "No items.",
        transport="noise",
    )


async def _get(args: argparse.Namespace, deps: Deps) -> Result:
    view = _view(args.view)
    if view is LibraryView.SPACES:
        raise invalid_input("spaces can be listed but not downloaded")
    port = _port(deps)
    folder = _folder(deps, args.out, args.overwrite)
    folder.check()
    async with port.session():
        items = await use_cases.resolve_items(port, view, args.id)
        report = await use_cases.save_items(port, items, folder)
    return _saved(report, "library items")


def _item_data(item: LibraryItem) -> dict[str, object]:
    path = item.ref.path.text if isinstance(item.ref, WorkspaceFile) else None
    return {
        "id": item.id,
        "view": item.view.value,
        "title": item.title,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "size": item.size,
        "mime_type": item.mime_type,
        "conversation_id": item.conversation_id,
        "path": path,
    }


def _item_text(item: dict[str, object]) -> str:
    identifier = terminal_safe(str(item["id"]), 500, True)
    title = terminal_safe(str(item["title"] or "-"), 300, True)
    size = str(item["size"] if item["size"] is not None else "-")
    return f"{identifier} {title} {size}"


def _saved(report: use_cases.SaveReport, label: str) -> Result:
    data: dict[str, object] = {
        "saved": [str(path) for path in report.saved],
        "skipped": list(report.skipped),
        "conflicts": list(report.conflicts),
    }
    conflicts = ", ".join(report.conflicts) or "none"
    text = (
        f"{len(report.saved)} saved, {len(report.skipped)} skipped; "
        f"conflicts: {conflicts} ({label})."
    )
    return Result(data, text, exit_code=1 if report.conflicts else 0, transport="noise")

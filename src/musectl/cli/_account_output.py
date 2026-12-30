"""What the ``approvals``, ``goals``, ``tasks`` and ``connectors`` commands share: the port and the printing."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime
from typing import Any

from musectl.account import AccountPort
from musectl.cli import Deps, Result, require_transport
from musectl.domain.problem import invalid_input
from musectl.domain.terminal import terminal_safe
from musectl.domain.transport import Capability


def leaf(commands: Any, name: str, text: str, handler: Any) -> argparse.ArgumentParser:
    parser = commands.add_parser(name, help=text)
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.set_defaults(handler=handler)
    return parser


def account_port(deps: Deps) -> AccountPort:
    require_transport(deps, Capability.ACCOUNT_ITEMS)
    if deps.account is None:
        raise invalid_input("this command needs the Noise transport")
    return deps.account


def iso_text(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def fields(item: Any) -> dict[str, object]:
    return {
        key: iso_text(value) if isinstance(value, datetime) else value
        for key, value in asdict(item).items()
    }


def line(*parts: str | None) -> str:
    """The parts on one line; ``-`` where Muse did not say."""
    cells = ("-" if part is None else part for part in parts)
    return " ".join(_flat(cell) for cell in cells).rstrip()


def _flat(text: str, longest: int = 500) -> str:
    return terminal_safe(text.replace("\n", " "), longest, single_line=True)


def _whole(value: object) -> str:
    """A field of a single item, never cut."""
    if value is None or isinstance(value, bool):
        return {True: "yes", False: "no", None: "-"}[value]
    return _flat(str(value), len(str(value)))


def listing(name: str, found: tuple[Any, ...], lines: list[str]) -> Result:
    data: dict[str, object] = {name: [fields(item) for item in found]}
    return Result(data, "\n".join(lines) or f"No {name}.", transport="noise")


def details(data: dict[str, object], **printed: str | None) -> Result:
    """One ``name: value`` line per field; ``printed`` replaces the text of a value."""
    lines = [f"{key}: {_whole(value)}" for key, value in {**data, **printed}.items()]
    return Result(data, "\n".join(lines), transport="noise")

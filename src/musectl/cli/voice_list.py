"""``musectl voice list``: the Muse voice catalog, saved locally and refreshed on request."""

from __future__ import annotations

import argparse

from musectl.application.ports import VoicePort
from musectl.application.voices import VoiceListing, list_voices
from musectl.cli import Deps, Result, require_transport
from musectl.domain.problem import invalid_input
from musectl.domain.transport import Capability
from musectl.domain.voice import Voice, VoiceChanges, VoiceFilter

LIMIT_MAX = 5000


def add_list(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``voice list`` to the ``voice`` group."""
    leaf = commands.add_parser(
        "list", help="list Muse's voices (saved locally; --refresh reads Muse again)"
    )
    leaf.add_argument(
        "--refresh",
        action="store_true",
        help="read the catalog from Muse and report what changed",
    )
    leaf.add_argument("--gender", help="M, F or N (or masculine, feminine, neutral)")
    leaf.add_argument("--accent", help="part of an accent, for example UK or Southern")
    leaf.add_argument("--tone", help="part of a tone, for example Warm")
    leaf.add_argument(
        "--search", help="words that must all be in the name or description"
    )
    leaf.add_argument(
        "--limit", type=int, default=50, help=f"most voices to print, 1 to {LIMIT_MAX}"
    )
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(handler=_list)


async def _list(args: argparse.Namespace, deps: Deps) -> Result:
    if not 1 <= args.limit <= LIMIT_MAX:
        raise invalid_input(f"--limit must be between 1 and {LIMIT_MAX}")
    wanted = VoiceFilter.parse(
        gender=args.gender, accent=args.accent, tone=args.tone, search=args.search
    )
    if deps.voice_store is None:
        raise invalid_input("the local voice list is not available")

    def live() -> VoicePort:
        require_transport(deps, Capability.LIST_VOICES)
        if deps.voices is None:
            raise invalid_input("reading the voice catalog needs the Noise transport")
        return deps.voices

    listing = await list_voices(live, deps.voice_store(), refresh=args.refresh)
    matched = wanted.apply(listing.catalog.voices)
    return _result(listing, matched, args.limit)


def _result(listing: VoiceListing, matched: list[Voice], limit: int) -> Result:
    shown = matched[:limit]
    catalog = listing.catalog
    data: dict[str, object] = {
        "voices": [_voice(v) for v in shown],
        "matched": len(matched),
        "catalog": len(catalog.voices),
        "fetched_at": catalog.fetched_at.isoformat(),
        "refreshed": listing.refreshed,
        "changes": _changes(listing.changes) if listing.changes else None,
        "saved": listing.saved,
    }
    header = (
        f"{len(catalog.voices)} voices, read {catalog.fetched_at:%Y-%m-%d %H:%M} UTC; "
        f"showing {len(shown)} of {len(matched)} matching."
    )
    lines = [header]
    lines += [f"{v.name}  [{v.gender}, {v.accent}, {v.tone}]  {v.id}" for v in shown]
    if listing.changes is not None:
        lines.append(_change_text(listing.changes))
    if not listing.saved:
        lines.append(
            "The voice list could not be saved; the next run reads Muse again."
        )
    return Result(
        data, "\n".join(lines), transport="noise" if listing.refreshed else "cache"
    )


def _voice(v: Voice) -> dict[str, str]:
    return {
        "id": v.id,
        "name": v.name,
        "gender": v.gender,
        "accent": v.accent,
        "tone": v.tone,
        "description": v.description,
    }


def _changes(changes: VoiceChanges) -> dict[str, list[dict[str, str]]]:
    return {
        "added": [_voice(v) for v in changes.added],
        "removed": [_voice(v) for v in changes.removed],
        "changed": [_voice(v) for v in changes.changed],
    }


def _change_text(changes: VoiceChanges) -> str:
    counts = (
        f"Since the last reading: {len(changes.added)} added, "
        f"{len(changes.removed)} removed, {len(changes.changed)} changed."
    )
    marked = [
        *(f"+ {v.name}" for v in changes.added),
        *(f"- {v.name}" for v in changes.removed),
        *(f"~ {v.name}" for v in changes.changed),
    ]
    return "\n".join([counts, *marked])

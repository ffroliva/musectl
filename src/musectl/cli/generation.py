"""What every generation command shares: the run it records and the result it prints."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from importlib.metadata import version
from pathlib import Path

from musectl import configurator
from musectl.application.generate import Artifact
from musectl.cli import Result, chat_report, report_usage_failure
from musectl.domain.conversation import ChatTarget
from musectl.domain.generation_record import generation_record
from musectl.domain.guards import SpendGuard, parse_max_generations, parse_no_spend
from musectl.domain.history import Reference, RunSource, RunStart
from musectl.domain.media import MediaKind
from musectl.domain.problem import invalid_input
from musectl.domain.usage import percent


def spend_guard(source: RunSource, *, repeat: bool) -> SpendGuard:
    """The owner's limits; they bind the command line and the MCP tools alike."""
    return SpendGuard(
        no_spend=parse_no_spend(configurator.resolve_setting("MUSECTL_NO_SPEND")),
        max_generations=parse_max_generations(
            configurator.resolve_setting("MUSECTL_MAX_GENERATIONS")
        ),
        repeat=repeat,
        agent=source == "mcp",
    )


def run_start(
    command: str,
    kind: MediaKind,
    prompt: str,
    source: RunSource,
    options: Mapping[str, object],
    files: tuple[Path, ...] = (),
    *,
    repeat: bool = False,
) -> RunStart:
    """The run as it is asked for, with its input files hashed before anything is sent."""
    if any("\ud800" <= char <= "\udfff" for char in prompt):
        raise invalid_input("the text must not hold lone surrogates")
    return RunStart(
        command,
        kind,
        prompt,
        source,
        version("musectl"),
        {**options, "repeat": True} if repeat else options,
        tuple(map(_reference, files)),
    )


def _reference(path: Path) -> Reference:
    try:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            return Reference(path.name, digest, stream.tell())
    except OSError:
        raise invalid_input(f"reference is unreadable: {path.name}") from None


def saved(
    artifact: Artifact,
    target: ChatTarget,
    elapsed: float,
    cost: bool,
    measured: Mapping[str, object],
) -> Result:
    """The result of a finished generation; ``measured`` is what its kind adds."""
    chat, chat_line = chat_report(target, artifact.chat)
    values: dict[str, object] = {
        "status": "ok",
        "path": str(artifact.path),
        "bytes": artifact.size,
        "format": artifact.format,
        **measured,
        "elapsed_seconds": elapsed,
        "chat": chat,
    }
    text = str(artifact.path) + chat_line
    if cost:
        values["usage_before_percent"] = artifact.usage_before
        values["usage_after_percent"] = artifact.usage_after
        report_usage_failure(artifact.usage_after)
        text += (
            f"\nUsage before: {percent(artifact.usage_before)}; "
            f"after: {percent(artifact.usage_after)}"
        )
    if artifact.run is not None:
        values["record"] = generation_record(artifact.run)
    return Result(values, text)

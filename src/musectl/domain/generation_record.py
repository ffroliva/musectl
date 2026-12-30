"""The ``generation-record/1`` object: one finished generation, as printed and as stored."""

from __future__ import annotations

from musectl.domain.history import NOTHING_SENT, RunRecord
from musectl.domain.problem import PROBLEM_BASE, MuseProblem, ProblemDetails

SCHEMA = "generation-record/1"
# What the shared record can name; muse.ai has no control for the ones left null.
_OPTIONS = ("aspect", "resolution", "duration_s", "seed", "count")
_STATUS = {"ok": "ok", "fail": "failed", "interrupted": "interrupted"}
_REFUSED = "quota-exhausted"  # Muse declined; a refusal in free words stays `failed`


def generation_record(run: RunRecord) -> dict[str, object]:
    """``run`` as a record; a field musectl cannot know is ``null``."""
    return _record(run, run.detail)


def _record(run: RunRecord, detail: str | None) -> dict[str, object]:
    options = run.options or {}
    return {
        "schema": SCHEMA,
        "tool": {"name": "musectl", "version": run.tool_version},
        "operation": run.command.rsplit(" ", 1)[-1],
        "status": "refused" if run.problem_type == _REFUSED else _STATUS[run.status],
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "prompt": run.prompt,
        "model": {"name": None, "reported": False},  # no Muse reply names one
        "options": None
        if run.options is None
        else {**dict.fromkeys(_OPTIONS), **options},
        "references": None
        if run.references is None
        else [
            {"name": ref.name, "sha256": ref.sha256, "bytes": ref.bytes}
            for ref in run.references
        ],
        "ids": {"run": run.id, "conversation": run.conversation},
        "result": None
        if run.path is None
        else {
            "path": run.path,
            "sha256": run.sha256,
            "bytes": run.bytes,
            "format": run.format,
            "width": run.width,
            "height": run.height,
            "duration_s": run.duration_seconds,
        },
        "spend": {
            "unit": "weekly_quota_percent",
            "before": run.usage_before,
            "after": run.usage_after,
            "charged": _charged(run),
        },
        "problem": None
        if run.problem_type is None
        else {"type": PROBLEM_BASE + run.problem_type, "detail": detail},
    }


def failure_body(
    problem: ProblemDetails, exc: BaseException | None = None
) -> dict[str, object]:
    """What a failed command prints; with the record if ``exc`` ended a generation."""
    body: dict[str, object] = {"status": "fail", "error": problem.to_dict()}
    if isinstance(exc, MuseProblem) and exc.run is not None:
        # The detail as reported: an MCP server may have withheld Muse's reply from it.
        body["record"] = _record(exc.run, problem.detail)
    return body


def _charged(run: RunRecord) -> str:
    if run.problem_type in NOTHING_SENT:
        return "no"
    before, after = run.usage_before, run.usage_after
    rose = before is not None and after is not None and after > before
    # A small generation can leave the whole percentage where it was.
    return "yes" if rose else "maybe"

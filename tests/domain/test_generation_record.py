"""The record of one generation, against the schema that the other tools share."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from musectl.domain.generation_record import generation_record
from musectl.domain.history import Reference, RunRecord

SCHEMA = Path(__file__).parents[2] / "schemas" / "generation-record-1.schema.json"
VALIDATOR = Draft202012Validator(
    json.loads(SCHEMA.read_text(encoding="utf-8")),
    format_checker=Draft202012Validator.FORMAT_CHECKER,
)
AT = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
OK = RunRecord(
    id=7,
    started_at=AT,
    finished_at=AT,
    status="ok",
    command="image i2i",
    prompt="a fox",
    prompt_sha256="0" * 64,
    source="cli",
    problem_type=None,
    detail=None,
    path="fox.webp",
    format="webp",
    bytes=9,
    width=16,
    height=9,
    duration_seconds=None,
    elapsed_seconds=1.0,
    usage_before=3,
    usage_after=4,
    tool_version="0.4.0",
    options={"aspect": "16:9"},
    references=(Reference("a.png", "a" * 64, 3), Reference("b.png", "b" * 64, 4)),
    sha256="c" * 64,
    conversation="side-1",
)


def failed(problem: str, **changes: object) -> RunRecord:
    base = replace(OK, status="fail", problem_type=problem, detail="why", path=None)
    return replace(base, **changes)  # type: ignore[arg-type]


def test_a_finished_run_as_a_record() -> None:
    record = generation_record(OK)
    VALIDATOR.validate(record)
    assert record["operation"] == "i2i"
    assert record["tool"] == {"name": "musectl", "version": "0.4.0"}
    assert record["model"] == {"name": None, "reported": False}
    assert record["options"] == {
        "aspect": "16:9",
        "resolution": None,
        "duration_s": None,
        "seed": None,
        "count": None,
    }
    assert record["ids"] == {"run": 7, "conversation": "side-1"}
    references = record["references"]
    assert isinstance(references, list)
    assert [r["name"] for r in references] == ["a.png", "b.png"]


@pytest.mark.parametrize(
    ("run", "status"),
    [
        (failed("no-media"), "failed"),
        (failed("quota-exhausted"), "refused"),
        (failed("interrupted", status="interrupted"), "interrupted"),
    ],
)
def test_a_run_without_a_result_keeps_its_request(run: RunRecord, status: str) -> None:
    record = generation_record(run)
    VALIDATOR.validate(record)
    assert (record["status"], record["result"]) == (status, None)
    assert record["prompt"] == "a fox"
    assert record["references"] != []
    problem = record["problem"]
    assert isinstance(problem, dict)
    assert problem["type"].endswith(f"#{run.problem_type}")
    assert problem["detail"] == "why"


@pytest.mark.parametrize(
    ("run", "charged"),
    [
        (OK, "yes"),
        (replace(OK, usage_after=3), "maybe"),
        (replace(OK, usage_after=None), "maybe"),
        (failed("rate-limited"), "no"),
        (failed("no-media", usage_after=3), "maybe"),
    ],
)
def test_charged_says_only_what_is_known(run: RunRecord, charged: str) -> None:
    spend = generation_record(run)["spend"]
    assert isinstance(spend, dict)
    assert spend["charged"] == charged


def test_a_row_of_an_older_version_says_null_not_empty() -> None:
    old = replace(
        OK,
        tool_version=None,
        options=None,
        references=None,
        sha256=None,
        conversation=None,
    )
    record = generation_record(old)
    VALIDATOR.validate(record)
    assert (record["options"], record["references"]) == (None, None)

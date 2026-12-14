import re
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path

import pytest

from musectl.domain.history import (
    NOTHING_SENT,
    RunOutcome,
    RunRecord,
    RunStart,
    prompt_hash,
)
from musectl.domain.media import MediaKind


def test_prompt_hash_is_sha256_of_utf8():
    assert (
        prompt_hash("café")
        == "850f7dc43910ff890f8879c0ed26fe697c93a067ad93a7d50f466a7028a9bf4e"
    )


def test_run_value_objects_keep_their_fields():
    started = RunStart("image", MediaKind.IMAGE, "a prompt", "cli")
    outcome = RunOutcome("ok", None, None, "out.png", "png", 12, 3, 4, None, 1.5, 8, 7)
    record = RunRecord(
        1,
        datetime(2026, 12, 13, tzinfo=UTC),
        None,
        "running",
        "image",
        "a prompt",
        prompt_hash("a prompt"),
        "cli",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        1.5,
        8,
        7,
    )
    assert started.prompt == "a prompt"
    assert outcome.status == "ok"
    assert record.id == 1
    for obj, field in ((started, "command"), (outcome, "status"), (record, "id")):
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field, "changed")


def test_nothing_sent_matches_problem_table() -> None:
    table = Path(__file__).parents[2] / "docs" / "problems.md"
    rows = re.findall(
        r"^\| \[`([^`]+)`\]\(#[-a-z]+\) \|[^|]+\|[^|]+\|[^|]+\| ([^|]+) \|$",
        table.read_text(),
        re.MULTILINE,
    )
    assert (
        frozenset(slug for slug, sent in rows if sent.strip() == "No") == NOTHING_SENT
    )

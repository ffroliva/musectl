"""CodeQL analyses both long-lived branches."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "codeql.yml"


@pytest.mark.parametrize("event", ["push", "pull_request"])
def test_codeql_runs_for_develop_and_main(event: str) -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    found = re.search(rf"^  {event}:\n    branches: \[([^\]]*)\]", text, re.MULTILINE)
    assert found, f"codeql.yml: no branch filter under {event}"
    assert {b.strip() for b in found[1].split(",")} == {"develop", "main"}

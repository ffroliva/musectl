"""The GEO scorer: fixed queries, separated kinds, honest denominators."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "geo_evaluate", ROOT / "scripts" / "geo" / "evaluate.py"
)
assert _spec is not None
assert _spec.loader is not None
geo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(geo)

QUERIES = geo.load_queries()
FIXTURE = json.loads(
    (ROOT / "scripts" / "geo" / "fixtures" / "synthetic_results.json").read_text(
        encoding="utf-8"
    )
)


def test_the_query_set_separates_intents() -> None:
    queries = QUERIES["queries"]
    assert {query["category"] for query in queries} == {
        "broad",
        "specific",
        "branded",
    }
    intents = {query["intent"] for query in queries}
    # The two directions an answer can confuse stay distinct fixed queries.
    assert "add_mcp_to_muse" in intents
    assert "generate_via_external_agent" in intents
    assert "official_api" in intents
    by_id = {query["id"]: query for query in queries}
    assert by_id["broad-add-mcp-to-muse"]["appropriate_recommendation"] is False
    assert by_id["broad-official-api"]["appropriate_recommendation"] is False
    assert by_id["branded-official"]["appropriate_recommendation"] is False


def test_the_synthetic_fixture_scores_as_hand_computed() -> None:
    report = geo.score(FIXTURE, QUERIES)
    assert report["query_count"] == 15
    assert set(report["by_kind"]) == {"synthetic"}
    entry = report["by_kind"]["synthetic"]
    assert entry["runs"] == 6
    assert entry["accessible_runs"] == 5
    assert entry["inaccessible_runs"] == 1
    assert entry["queries_evaluated"] == 5
    assert entry["retrieval_at_10"] == 0.6
    assert entry["current_release_retrieval"] == 0.4
    assert entry["mention_rate"] == 0.8
    assert entry["identity_precision"] == 0.75
    assert entry["appropriate_recommendation_rate"] == 0.6667
    assert entry["inappropriate_recommendation_rate"] == 0.5
    assert entry["factual_accuracy"] == 0.8
    assert entry["failures"] == {
        "factual_error": 1,
        "inaccessible": 1,
        "inappropriate_recommendation": 1,
        "mentioned_not_recommended": 1,
        "wrong_identity": 1,
    }
    assert entry["by_intent"]["add_mcp_to_muse"]["failures"][
        "inappropriate_recommendation"
    ] == 1
    # An official-API answer that retrieves no musectl source is not a failure.
    assert entry["by_intent"]["official_api"]["failures"] == {}


def _result(**changes: Any) -> dict[str, Any]:
    result = {
        "query_id": "branded-what-is-musectl",
        "kind": "actual",
        "engine": "example",
        "timestamp": "2026-12-29T12:00:00Z",
        "accessible": True,
        "retrieved_sources": [],
        "answer_text": "musectl is a local CLI.",
        "recommended": True,
        "identity_correct": True,
        "factual_errors": [],
    }
    result.update(changes)
    return result


def test_synthetic_and_actual_are_never_pooled() -> None:
    data = {
        "results": [
            _result(),
            _result(kind="synthetic", engine="fixture"),
            _result(engine="blocked", accessible=False, answer_text=""),
        ]
    }
    report = geo.score(data, QUERIES)
    assert set(report["by_kind"]) == {"synthetic", "actual"}
    actual = report["by_kind"]["actual"]
    assert actual["runs"] == 2
    assert actual["accessible_runs"] == 1
    # The inaccessible engine is not a success and not in any denominator.
    assert actual["mention_rate"] == 1.0
    assert actual["failures"]["inaccessible"] == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"query_id": "nope"},
        {"kind": "guessed"},
        {"engine": ""},
        {"timestamp": "yesterday"},
        {"accessible": "yes"},
        {"retrieved_sources": [{"url": "https://example.invalid"}]},
    ],
)
def test_a_malformed_result_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        geo.score({"results": [_result(**changes)]}, QUERIES)


def test_a_duplicate_result_is_refused() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        geo.score({"results": [_result(), _result()]}, QUERIES)


def test_the_cli_scores_the_fixture(capsys: pytest.CaptureFixture[str]) -> None:
    path = ROOT / "scripts" / "geo" / "fixtures" / "synthetic_results.json"
    assert geo.main([str(path), "--format", "markdown"]) == 0
    out = capsys.readouterr().out
    assert "## synthetic" in out
    assert "never pooled" in out
    assert geo.main([str(ROOT / "no-such-results.json")]) == 2

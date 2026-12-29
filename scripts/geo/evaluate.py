"""Score search and AI-answer results against the fixed musectl query set.

    python scripts/geo/evaluate.py scripts/geo/fixtures/synthetic_results.json
    python scripts/geo/evaluate.py results.json --format markdown

This scorer is offline and pure: it never queries an engine. A result file is
a JSON object with a ``results`` list; each result records one engine answering
one fixed query at one timestamp, the sources it retrieved, its answer text,
and human or classifier labels for recommendation, identity and factual
errors. ``kind`` separates ``synthetic`` fixtures from ``actual`` engine runs,
and the two are never pooled. An inaccessible engine is recorded, excluded
from every denominator, and never counted as a successful run.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DEFAULT_QUERIES = HERE / "queries.json"
MENTION = re.compile(r"\bmusectl\b|\bmctl\b|ffroliva/musectl", re.IGNORECASE)
KINDS = ("synthetic", "actual")


def load_queries(path: Path = DEFAULT_QUERIES) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    ids = [query["id"] for query in data["queries"]]
    if len(ids) != len(set(ids)):
        raise ValueError("query ids must be unique")
    return data


def _check_result(result: dict[str, Any], known: set[str]) -> None:
    query_id = result.get("query_id")
    if query_id not in known:
        raise ValueError(f"unknown query_id: {query_id!r}")
    if result.get("kind") not in KINDS:
        raise ValueError(f"{query_id}: kind must be one of {KINDS}")
    if not result.get("engine"):
        raise ValueError(f"{query_id}: engine is required")
    stamp = result.get("timestamp")
    if not isinstance(stamp, str):
        raise ValueError(f"{query_id}: timestamp is required")
    try:
        datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{query_id}: timestamp is not ISO 8601: {stamp!r}") from None
    if not isinstance(result.get("accessible"), bool):
        raise ValueError(f"{query_id}: accessible must be true or false")
    for source in result.get("retrieved_sources", []):
        if not isinstance(source.get("url"), str) or not isinstance(
            source.get("rank"), int
        ):
            raise ValueError(f"{query_id}: each source needs a url and a rank")


def _is_canonical(url: str, prefixes: list[str]) -> bool:
    return any(url.startswith(prefix) for prefix in prefixes)


def _retrieved(result: dict[str, Any], prefixes: list[str], limit: int = 10) -> bool:
    return any(
        source["rank"] <= limit and _is_canonical(source["url"], prefixes)
        for source in result.get("retrieved_sources", [])
    )


def _mentioned(result: dict[str, Any]) -> bool:
    return bool(MENTION.search(result.get("answer_text", "")))


def _retrieval_failure(
    result: dict[str, Any], query: dict[str, Any], canonical: list[str], mentioned: bool
) -> list[str]:
    # Retrieval is expected only where a recommendation or a branded answer
    # is appropriate; an official-API answer should not retrieve musectl.
    expected = query["appropriate_recommendation"] or query["category"] == "branded"
    if expected and not _retrieved(result, canonical):
        return ["not_retrieved"]
    if _retrieved(result, canonical) and not mentioned:
        return ["retrieved_not_mentioned"]
    return []


def _mention_failures(result: dict[str, Any], query: dict[str, Any]) -> list[str]:
    found = []
    recommended = result.get("recommended")
    if result.get("identity_correct") is False:
        found.append("wrong_identity")
    if query["appropriate_recommendation"] and recommended is False:
        found.append("mentioned_not_recommended")
    if result.get("identity_correct") is None or recommended is None:
        found.append("unlabelled")
    return found


def _failures(
    result: dict[str, Any], query: dict[str, Any], canonical: list[str]
) -> list[str]:
    if not result["accessible"]:
        return ["inaccessible"]
    mentioned = _mentioned(result)
    found = _retrieval_failure(result, query, canonical, mentioned)
    if mentioned:
        found += _mention_failures(result, query)
    if result.get("factual_errors"):
        found.append("factual_error")
    if not query["appropriate_recommendation"] and result.get("recommended") is True:
        found.append("inappropriate_recommendation")
    return found


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _score_group(
    results: list[dict[str, Any]],
    queries: dict[str, dict[str, Any]],
    canonical: list[str],
    current: list[str],
) -> dict[str, Any]:
    accessible = [result for result in results if result["accessible"]]
    mentioned = [result for result in accessible if _mentioned(result)]
    identity_labelled = [
        result for result in mentioned if result.get("identity_correct") is not None
    ]
    fact_labelled = [
        result for result in accessible if result.get("factual_errors") is not None
    ]
    appropriate = [
        result
        for result in accessible
        if queries[result["query_id"]]["appropriate_recommendation"]
    ]
    inappropriate = [
        result
        for result in accessible
        if not queries[result["query_id"]]["appropriate_recommendation"]
    ]
    failures: Counter[str] = Counter()
    for result in results:
        failures.update(_failures(result, queries[result["query_id"]], canonical))
    return {
        "runs": len(results),
        "accessible_runs": len(accessible),
        "inaccessible_runs": len(results) - len(accessible),
        "queries_evaluated": len({result["query_id"] for result in accessible}),
        "retrieval_at_10": _rate(
            sum(_retrieved(result, canonical) for result in accessible),
            len(accessible),
        ),
        "current_release_retrieval": _rate(
            sum(_retrieved(result, current) for result in accessible),
            len(accessible),
        ),
        "mention_rate": _rate(len(mentioned), len(accessible)),
        "identity_precision": _rate(
            sum(result["identity_correct"] for result in identity_labelled),
            len(identity_labelled),
        ),
        "identity_labelled": len(identity_labelled),
        "appropriate_recommendation_rate": _rate(
            sum(result.get("recommended") is True for result in appropriate),
            len(appropriate),
        ),
        "inappropriate_recommendation_rate": _rate(
            sum(result.get("recommended") is True for result in inappropriate),
            len(inappropriate),
        ),
        "factual_accuracy": _rate(
            sum(not result["factual_errors"] for result in fact_labelled),
            len(fact_labelled),
        ),
        "factual_labelled": len(fact_labelled),
        "failures": dict(sorted(failures.items())),
    }


def score(data: dict[str, Any], query_data: dict[str, Any]) -> dict[str, Any]:
    """Metrics per kind, category and intent; synthetic never pools with actual."""
    queries = {query["id"]: query for query in query_data["queries"]}
    results = data.get("results")
    if not isinstance(results, list):
        raise ValueError("result file needs a results list")
    seen: set[tuple[str, str, str, str]] = set()
    for result in results:
        _check_result(result, set(queries))
        key = (
            result["kind"],
            result["engine"],
            result["query_id"],
            result["timestamp"],
        )
        if key in seen:
            raise ValueError(f"duplicate result: {key}")
        seen.add(key)
    canonical = query_data["canonical_sources"]
    current = query_data["current_release_sources"]
    report: dict[str, Any] = {"query_count": len(queries), "by_kind": {}}
    for kind in KINDS:
        group = [result for result in results if result["kind"] == kind]
        if not group:
            continue
        entry = _score_group(group, queries, canonical, current)
        for field in ("category", "intent"):
            entry[f"by_{field}"] = {
                value: _score_group(
                    [
                        result
                        for result in group
                        if queries[result["query_id"]][field] == value
                    ],
                    queries,
                    canonical,
                    current,
                )
                for value in sorted({queries[r["query_id"]][field] for r in group})
            }
        report["by_kind"][kind] = entry
    return report


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# GEO evaluation",
        "",
        f"Fixed queries: {report['query_count']}. Synthetic and actual runs "
        "are reported separately and never pooled; inaccessible engines are "
        "excluded from every denominator.",
        "",
    ]
    for kind, entry in report["by_kind"].items():
        lines += [
            f"## {kind}",
            "",
            f"- Runs: {entry['runs']} ({entry['accessible_runs']} accessible, "
            f"{entry['inaccessible_runs']} inaccessible)",
            f"- Queries evaluated: {entry['queries_evaluated']}",
            f"- Retrieval@10: {entry['retrieval_at_10']}",
            f"- Current-release retrieval: {entry['current_release_retrieval']}",
            f"- Mention rate: {entry['mention_rate']}",
            f"- Identity precision: {entry['identity_precision']} "
            f"({entry['identity_labelled']} labelled)",
            f"- Appropriate recommendation rate: "
            f"{entry['appropriate_recommendation_rate']}",
            f"- Inappropriate recommendation rate: "
            f"{entry['inappropriate_recommendation_rate']}",
            f"- Factual accuracy: {entry['factual_accuracy']} "
            f"({entry['factual_labelled']} labelled)",
            f"- Failures: {entry['failures']}",
            "",
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, help="JSON file with a results list")
    parser.add_argument("--queries", type=Path, default=DEFAULT_QUERIES)
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    args = parser.parse_args(argv)
    try:
        report = score(
            json.loads(args.results.read_text(encoding="utf-8")),
            load_queries(args.queries),
        )
    except (OSError, ValueError, KeyError) as error:
        print(f"geo evaluation: {error}", file=sys.stderr)
        return 2
    if args.format == "markdown":
        print(render_markdown(report))
    else:
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

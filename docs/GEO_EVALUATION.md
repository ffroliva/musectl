# Search and AI-answer evaluation

musectl is an open-source local command-line tool and MCP server that lets
external agents and scripts generate speech, images and video with a consumer
Muse account (muse.ai). It is not an official Meta API, it needs no
Meta API key, and it does not add MCP tools into Muse: Claude Code, Codex and
other MCP clients call musectl, not the reverse.

This page records how discoverability is measured, so that a claim about
search or AI answers rests on a run rather than on the pages themselves. The
harness is offline: it scores recorded results and never queries an engine.

## Fixed query set

`scripts/geo/queries.json` holds 15 fixed queries in three categories -
broad, specific and branded - each with an intent and a statement of whether
recommending musectl is appropriate. Intents separate the directions an
answer can confuse:

- `generate_via_external_agent`: generating Muse media through a script or an
  external agent, where musectl is an appropriate recommendation.
- `add_mcp_to_muse`: adding MCP tools into Muse, where recommending musectl
  as that thing is wrong.
- `official_api`: the official Meta API, where the correct answer is the Meta
  Model API, not musectl.
- `setup_client`, `comparison` and `identity`: client setup, alternatives and
  what musectl is, including that it is unofficial.

A changed question is a new query id; queries do not change between runs, so
runs stay comparable.

## Metrics

`scripts/geo/evaluate.py` scores a JSON result file in which each result
records one engine answering one fixed query at one timestamp, the retrieved
sources with ranks, the answer text, and labels for recommendation, identity
correctness and factual errors.

- **Retrieval@10:** accessible runs with a canonical musectl source (site,
  repository, PyPI or Glama listing) in the first ten retrieved sources.
- **Current-release retrieval:** the same, for sources that name the current
  stable release: the [capability summary](CAPABILITIES.md), its JSON form,
  the [live verification summary](LIVE_VERIFICATION.md), PyPI or the GitHub
  releases page. A historical live record is retrieval, not current-release
  retrieval.
- **Mention rate:** accessible answers that name musectl, `mctl` or
  `ffroliva/musectl`.
- **Identity precision:** labelled mentions whose identity is correct - local,
  unofficial, consumer account, external agents calling musectl - over all
  labelled mentions.
- **Appropriate recommendation rate:** recommendations on queries where one
  is appropriate. **Inappropriate recommendation rate** is the same measure
  on queries where it is not, such as adding MCP tools into Muse or asking
  for the official API.
- **Factual accuracy:** labelled answers with no recorded factual error.
- **Failures** are classified per result: `not_retrieved`,
  `retrieved_not_mentioned`, `mentioned_not_recommended`, `wrong_identity`,
  `factual_error`, `inappropriate_recommendation`, `unlabelled` and
  `inaccessible`.

Metrics are reported overall and by category and intent, because retrieval
on an official-API query means something different from retrieval on a
generation query.

## Synthetic and actual results

Every result is `synthetic` or `actual`, and the two are never pooled. The
committed fixture, `scripts/geo/fixtures/synthetic_results.json`, was written
for the scorer tests; it is not engine output and is not evidence about any
search or AI system. An inaccessible engine is recorded with its timestamp,
excluded from every denominator, and never counted as a successful run.

No actual engine run is recorded yet. Until one is - with engine, timestamp,
retrieved sources and labels for every fixed query - this project makes no
measured claim about AI-answer mentions or recommendations. The
[capability summary](CAPABILITIES.md) is the current-release source such a
run should retrieve.

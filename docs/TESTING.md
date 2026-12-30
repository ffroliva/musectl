# Testing

`musectl` uses three test tiers: unit, integration against a local copy of the page, and live
verification against muse.ai.

## Tiers

| Tier | Location | When it runs | What it covers |
|---|---|---|---|
| Unit | `tests/domain/`, `tests/application/`, `tests/cli/`, selected adapter and docs tests | Every commit and CI | Isolated rules, parsing, errors, and contracts |
| Integration | `tests/integration/` | Every commit and CI | Every leaf command through headless Chromium and a local page to session or output files |
| E2E (live) | `tests/e2e/test_live_commands.py` | Only by the owner or on request; full run before each final release | Commands against the live muse.ai page |
| Live checks | `tests/e2e/test_coverage_gate.py` and `tests/docs/test_live_guard.py` | Every commit | Local coverage and opt-in guard checks; no muse.ai access |

### Unit

Unit tests exercise domain validation, prompt building, media inspection, problem shapes,
application use cases, CLI parsing and exit codes, and focused adapter and documentation logic.

- **Proves:** isolated code honours its contract and invalid input is rejected before a request
  is sent.
- **Cannot prove:** the assembled browser and filesystem path behaves as a whole, or that
  muse.ai still behaves as expected.

### Integration

The suite in `tests/integration/` invokes every leaf command through `musectl.cli.run` with
headless Chromium, a local page on `127.0.0.1`, a temporary session store, a real file lock and
real file output. Its test gateway replaces the production browser launcher and page lifecycle;
it still creates a Chromium context using the saved session read from `SessionStore`, loads the first
page, and exercises the production CLI, gateway actions and storage-state loading. Each
command's exit code, JSON result and relevant saved file are checked. The suite runs on every
commit. Its coverage gate walks
`build_parser()` and fails when a leaf command has no integration case.

- **Proves:** CLI wiring, the browser adapter, session storage, locking and file output work
  together against the local page.
- **Cannot prove:** the live muse.ai page still has the same selectors, accepts the same prompts,
  or behaves like the local page.

### E2E (live)

Only tests in `tests/e2e/test_live_commands.py` contact the live muse.ai page. Pytest excludes
those marked tests by default, and they never run in CI. They require `MUSECTL_LIVE=1`; `auth
login` also requires `-s`, a terminal and a person. The coverage gate in `tests/e2e/` and the
guard unit checks in `tests/docs/` are local tests and do not contact muse.ai.
Live tests use one isolated `MUSECTL_HOME` for the session so auth actions do not change the
regular session. Collection orders login first and logout last, independent of file order.
Session-dependent cases require successful login in the same run, or a reused session, and skip with a reason
when login is absent or fails. The free selection therefore does not report these cases
as signed-in passes. Full live runs use serial execution (no xdist workers). Error paths marked `e2e_free` do not generate media or spend quota; generation markers identify voice,
image and video tests that can spend quota. The direct video case,
`test_video_t2v_live_without_a_browser`, also requires `MUSECTL_LIVE_NOISE_VIDEO=1`.
`test_chat_delete_live` deletes, for good, the side chat whose id is in `MUSECTL_LIVE_DELETE_CHAT`; without
it the test is skipped. It never picks a chat itself.
It permits a single submission and fails if the browser gateway starts Playwright.
The live coverage gate fails if a CLI leaf command
has no corresponding live test.

- **Proves:** the command works against the live site at the time and on the account recorded.
- **Cannot prove:** compatibility after the page changes, or behaviour on unrecorded platforms,
  plans or edge cases.

Before each final release, the owner runs the full live suite and records the results for every
leaf command in `docs/LIVE_VERIFICATION_v<version>.md`. Final releases require this record;
pre-releases are exempt. A row marked
`Pending` does not count as a result. Collection can be checked safely without running a test:

```sh
uv run pytest --collect-only -m e2e
```

## Continuous integration

The pull-request pipeline in `.github/workflows/ci.yml` is bounded at five minutes. Every job has a
timeout, and the longest chain is a test shard, at two minutes, then the required check or the
SonarQube Cloud job, at three. A pull request starts few enough jobs for the account to run them at
the same time: a job that waits for a runner delays the result more than a longer job does. A job
that exceeds its limit is cancelled, and the run fails.

| Job | What it runs |
|---|---|
| Lint and types | `ruff check`, `ruff format --check` and `pyright` |
| Tests (browser-1 to browser-3) | `tests/adapters/` and `tests/integration/`, a third each |
| Tests (site-1, site-2) | `tests/docs/test_site_builder.py`, half each |
| Tests (docs) | The other tests in `tests/docs/` |
| Tests (core) | Every other test, with no browser installed |
| Tests (system, shard) | On Windows, joined by macOS on pushes to `main`, scheduled runs and manual runs, without coverage data: the tests outside `tests/docs/`, in seven shards |
| Tests (system, site or docs shard) | `tests/docs/` on the same systems, in seven shards. A pull request skips them and runs these tests on Ubuntu only; a push to `develop` or `main` runs them, so a fault that only these systems show appears after the merge. The required check does not wait for them |
| First run (system) | The wheel of this commit in an isolated environment: the README browser install, a headless launch, `--version` and `docs`, on Windows and Ubuntu, joined by macOS on pushes to `main`, scheduled runs and manual runs |
| Lint, types and tests | The required check: it fails unless every job above that a pull request runs succeeds, then combines the data of the seven Ubuntu shards, fails under 90 % coverage and warns under 95 % |
| SonarQube Cloud | Sends the combined coverage to SonarQube Cloud when a token is available. It waits for the quality gate and fails with it, so a reliability, security or maintainability issue in new code blocks a merge into `develop`. A pull request from a fork has no token and is not analysed |
| Secrets, dependencies and workflows | The secret scan, `pip-audit`, `zizmor` and, on a pull request, the dependency review. The required check needs it |
| Swallowed errors (sharpit) | The tests that need no browser, run with `--sharpit`. The required check needs it |

[sharpit](https://github.com/ffroliva/sharpit) fails a test when a broad `except` in the code catches an error and
neither raises nor logs it. An error that must be swallowed is accepted at the test that proves it, with the reason:
`@pytest.mark.sharpit(allow_swallowed=True, reason="...")`. Its check for repeated queries is off, because each command
opens the local database again, and its advisors are off, because they inspect a web application. To run it:

```bash
uv run --group sharpit python -m pytest tests/adapters/test_telemetry_sqlite.py --no-cov --sharpit --sharpit-no-advisors
```

The slices of a shard are balanced by the test times in `tests/test_durations.json`. Windows shards
on pushes to `develop` report each test's time, and `.github/workflows/shard-times.yml` checks them weekly: when new
times narrow the gap between the slices of a shard by more than 15 % of their mean, it opens a pull
request with them. That needs the repository setting that allows GitHub Actions to create pull requests.

A new test directory runs in the core shards without a change to the workflow. A test that drives a
browser belongs in a browser, site or docs shard, which install headless Chromium. The documentation
tests read one site, built once per test run by the `built_site` fixture in
`tests/docs/conftest.py`. `tests/test_ci_shards.py` checks that each test file runs in one shard
or once across the slices of one, that the slices split their tests by measured time, that the required check needs every test job, and that the timeouts fit the budget.

## Time budget

The whole suite has a budget of three minutes with `uv run pytest --cov -n 4`. A longer run prints a
warning. Under `-n`, idle workers take over queued tests (`--dist=worksteal`). Work on other
changes stops until the slow tests are measured and their cost is removed,
without skipping a test or weakening an assertion.

## Why live tests are not in CI

Live tests do not run in CI because `auth login` needs a person, generation spends account quota,
and CI does not store a live session or cookie file.

## Rules

1. Every leaf command has an integration test and a live test; the two coverage gates enforce
   that requirement.
2. Live tests run only by the owner or on request, never in CI. The full live suite and its
   verification record are required before each final release.
3. No documentation claims behaviour that no test or live record covers. A claim about muse.ai
   needs a measurement; otherwise it is unknown.
4. Unit and integration tests use only the local page. Live tests require explicit opt-in and share
   one isolated `MUSECTL_HOME` for the session; the temporary home is removed after the run.

## Running tests

```sh
uv run pytest --cov -n 4
uv run pytest tests/integration -q
uv run pytest --collect-only -m e2e
MUSECTL_LIVE=1 uv run pytest -m e2e -s
MUSECTL_LIVE=1 MUSECTL_LIVE_REUSE_SESSION=1 uv run pytest -m e2e -s
uv run pytest tests/e2e/test_coverage_gate.py tests/docs/test_live_guard.py -q
uv run pytest tests/docs -q
```

The live run requires `MUSECTL_LIVE=1` and spends quota for generation tests. With
`MUSECTL_LIVE_REUSE_SESSION=1` it starts from a copy of the session of the profile in use, so nobody
signs in: the `auth login` case is skipped, and logout removes only the copy. A change to the sign-in
needs a run without it. A run that is killed can leave its temporary home, with a session in it, in the
pytest temporary folder; delete that folder.

The test of the real word-timing recogniser is skipped unless the `timings` extra is installed and
`MUSECTL_TEST_TIMINGS_MODEL` names a folder that holds the pinned model.

## See also

- [Development](DEVELOPMENT.md)
- [Architecture](ARCHITECTURE.md)
- [Authentication](AUTHENTICATION.md)
- [Live verification v0.2.0](LIVE_VERIFICATION_v0.2.0.md)

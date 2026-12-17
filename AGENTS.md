# AGENTS.md: musectl

> Entry point for coding agents working **on** this repository. To only use the tool, read
> `musectl --help` and `musectl docs`.

## Project at a glance

- Python 3.12+ CLI (`musectl`, alias `mctl`) that drives the muse.ai chat in a headless Chromium.
- `uv`-managed, `hatchling` builds, `pytest`, `ruff`, `pyright`. Two runtime dependencies:
  Playwright and `mcp`.
- Independent of Meta. Published to PyPI as `musectl`.

## Layout

| Path | Holds |
|---|---|
| `src/musectl/domain/` | Requests, script checks, problem types, file inspection. No I/O |
| `src/musectl/application/` | The `generate` use case and the ports it needs |
| `src/musectl/adapters/` | muse.ai page driver, session store, lock, file output |
| `src/musectl/configurator.py` | `Deps` and the adapter factories; the only importer of `adapters` outside it |
| `src/musectl/cli/` | One module per command group |
| `tests/` | Mirrors the package; `tests/adapters/` holds the local copy of the page |
| `tests/integration/` | CLI tests against the local page and the leaf-command gate |
| `tests/e2e/test_live_commands.py` | Opt-in live tests against muse.ai; excluded by default and never run in CI |
| `tests/e2e/test_coverage_gate.py` | Local live-coverage check; safe in the default suite |
| `tests/docs/` | The tests that check the documentation and final-release live records |
| `tools/inspect/` | Live probes, run by hand only, excluded from the test run |
| `docs/` | User and contributor pages; `docs/okf/` records how muse.ai behaves |

## Commands that verify a change

```bash
uv sync
uv run pytest --cov -n 4
uv run ruff check src tests
uv run ruff format --check src tests
uv run pyright
uv run pip-audit --skip-editable
uv run zizmor .
```

Coverage must stay at 90 % or above; the target is 95 %.
The suite ends within three minutes; a run that prints the budget warning stops other work until
the tests are optimized ([docs/TESTING.md](docs/TESTING.md#time-budget)).
SonarQube keeps zero open issues. ruff enforces the common ones at commit time: `PT012` and
`PT018` for focused test assertions and `C901` with a complexity limit of 10.

## Never

- **Never spend quota.** Do not run a generation command, `credits` or any `auth` command while
  working on the code. `--help`, `--version` and `docs` are safe.
- Only `tests/e2e/test_live_commands.py` contacts muse.ai; its marked tests require explicit
  opt-in and never run in CI. Other files under `tests/e2e/` are local checks. Never run
  `tools/inspect/` unasked.
- **Never read session data**: `~/.musectl`, `MUSECTL_HOME`, `.auth/`, session files or
  HAR files.
- **Never re-send a prompt** automatically, in code or by hand.
- **Never change or remove the licence.** This project is licensed under the MIT License
  ([LICENSE](LICENSE)).

## Code rules

- Keep the layers: `domain` imports no adapter, and `application` reaches the outside only
  through its ports.
- `cli` and `mcp` take every adapter from `configurator.py`, through `Deps` or one of its
  functions; `tests/test_configurator.py` refuses any other import of `musectl.adapters`.
- Failures are `MuseProblem` with an entry in `docs/problems.md`. That file keeps its path and
  its `## <slug>` headings: every problem `type` URL points at them.
- A problem message never carries a session URL.
- Input that cannot succeed is refused before anything is sent.
- Every leaf command has an integration test against the local page (enforced by
  `tests/integration/test_coverage_gate.py`) and a live test in `tests/e2e/`.
- Unit tests cover isolated logic; integration tests run on every commit but cannot prove that
  muse.ai still behaves like the local page; live tests run only by the owner or on request.
- Before each final release, run the full live suite and record results in
  `docs/LIVE_VERIFICATION_v<version>.md`.

## Documentation rules

- Formal, neutral, third person, present tense, for a reader with no access to any working
  session.
- No local paths, user names, account details, plans or working notes.
- Every claim comes from the code, a measurement or `docs/okf/`. No documentation claims a
  behaviour that no test or live record covers; anything else is "unknown".
- Every command example must be one the parser accepts.
- `tests/docs/` checks the documentation; run it after editing any page.
- A user-visible change adds a line under `[Unreleased]` in [CHANGELOG.md](CHANGELOG.md).

## Commit and branch rules

- `develop` is the default integration branch; feature pull requests target `develop`.
- Release branches use `chore/release-vX.Y.Z` and merge into `main` with a merge commit.
- Use Conventional Commit subjects, cryptographically sign commits, and do not add AI attribution.
- The versioned hooks live in `.githooks/`; enable them with `git config core.hooksPath .githooks`.
- Release tags are annotated and signed. Obtain the release owner's explicit go-ahead before
  pushing a tag. See [RELEASE.md](RELEASE.md).

## Read next

- [docs/INDEX.md](docs/INDEX.md): documentation index
- [docs/TESTING.md](docs/TESTING.md): test tiers and release gates
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): design
- [CONTRIBUTING.md](CONTRIBUTING.md): how a change gets in
- [KNOWN_ISSUES.md](KNOWN_ISSUES.md): known limits

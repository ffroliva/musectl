# Contributing to musectl

This page describes how a change to `musectl` is made and checked. Before `1.0.0`, APIs may
change between minor versions.

## Set up

Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run playwright install chromium
uv run pytest --cov -n 4
uv run ruff check src tests
uv run ruff format --check src tests
uv run pyright
```

Coverage must stay at 90 % or above. More detail is in
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) and [docs/TESTING.md](docs/TESTING.md).

## Rules for a change

The [engine rules](docs/ENGINE_RULES.md) say what the tool guarantees and which tests prove it.
A pull request states which of them it touches.

1. **Test first.** A behaviour change comes with a test that fails without it. Every leaf
   command has an integration test against the local page, enforced by
   `tests/integration/test_coverage_gate.py`, and a live test in `tests/e2e/`. See
   [docs/TESTING.md](docs/TESTING.md) for the three tiers.
2. **Keep live tests opt-in.** The live suite is excluded by default and never runs in CI; the
   owner runs it or requests it. It can spend quota. Run the full suite and record the results
   before each final release.
3. **Never re-send a prompt.** A generation spends the account's quota.
4. **Refuse before spending.** Input that cannot succeed is rejected before anything is sent.
5. **Verified beats claimed.** No documentation claims a behaviour that no test or live record
   covers. A statement about muse.ai needs a measurement; without one, say that it is unknown.
6. **Keep the layers.** `domain` has no I/O; `application` defines the ports; `adapters`
   implement them; `configurator` wires them together.
7. **Update the documents** the change touches, and add a line under `[Unreleased]` in
   [CHANGELOG.md](CHANGELOG.md).

A pull request records the delivery gates in its description; the form lists them, and the
[workflow skill](skills/workflow/SKILL.md#gates) says what each one needs.

## Working with a coding agent

The project workflow is written as skills in [skills/](skills/README.md), with routing in
[AGENTS.md](AGENTS.md#skill-routing).

## Commits and branches

Use Conventional Commit subjects such as `feat(mcp): add a read tool`. Commits must be
cryptographically signed and must not credit an AI assistant, as a trailer, a footer or the
author. CI refuses AI attribution with `scripts/ci/check_commit_trailers.py` on every pull
request and push. Install the versioned hooks with `git config core.hooksPath .githooks`: the
`commit-msg` hook runs the same check on each message, and `pre-commit` runs Ruff on staged
Python files and, when [gitleaks](https://github.com/gitleaks/gitleaks) 8.19 or later is installed, looks for secrets in
the staged change. Configure Git signing with `git config commit.gpgsign true` and a GPG or SSH key
registered with the GitHub account.

`develop` is the default integration branch. Feature branches target `develop`. Only release
branches (`chore/release-vX.Y.Z`) and `hotfix/*` branches target `main`; release tags are signed and pushed only after the
release owner gives explicit go-ahead. See [RELEASE.md](RELEASE.md) for the complete sequence.

## Reporting a problem

Open a [bug report or a feature request](https://github.com/ffroliva/musectl/issues/new/choose).
A bug report asks for the install method, the command, the exit code, the problem object
(`--json`), the operating system and `musectl --version`. Report a security defect privately, as
[SECURITY.md](SECURITY.md) describes.

Never attach `session.json`, cookies, HAR captures, screenshots of a signed-in page or anything
from the musectl home (`~/.musectl` or `MUSECTL_HOME`).
Before posting a command or its output in an issue or a pull request, remove conversation
and media links, account emails and balances, private prompt text, local paths (they carry the OS
user name), Muse's reply text, and conversation titles and IDs. Keep the `type` URL of a problem object.

## Third-party code

Code adapted from another project keeps a note naming its source, and its licence text is added
to [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

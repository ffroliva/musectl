# Development Workflow

## Setup

```sh
git clone git@github.com:ffroliva/musectl.git
cd musectl
uv sync
uvx --from playwright==1.65.3 playwright install chromium
```

## Checks

```sh
uv run pytest --cov -n 4
uv run ruff check src tests
uv run pyright
```

Coverage below 90% fails the run; the target is 95%. `sonar-project.properties` configures a SonarQube scan.

Two further checks run in CI and locally:

```bash
uv run pip-audit --skip-editable
uv run zizmor .
```

`ruff` includes the bandit security rules (`S`). CI also scans for secrets with gitleaks; see
[SECURITY.md](SECURITY.md#automated-checks).

## Tests and the live site

The unit and integration runs never reach muse.ai. Integration tests in `tests/integration/`
run every commit against a local copy of the page on `127.0.0.1`; they verify the CLI, browser,
session store and file output together but cannot prove that muse.ai still behaves the same way.
Live tests in `tests/e2e/` are excluded by default and never run in CI. The owner runs them or
requests them; generation can spend quota. Before each final release, the full live suite is run
and recorded in `docs/LIVE_VERIFICATION_v<version>.md`. See [Testing](TESTING.md) for all three
tiers and their limits.

Do not run generation commands against the regular saved session as tests. Live verification
uses the opt-in suite and an isolated session directory; generation tests can spend quota.

What a live run shows about muse.ai is recorded in the [knowledge notes](okf/index.md) and,
for a release, in a [live verification](LIVE_VERIFICATION_v0.2.0.md) page.

The notes follow Open Knowledge Format 0.3. A new page needs `type`, `title`, `description`, `tags`
and `verified` with the date of each check in its front matter, and an entry in `docs/okf/index.md`;
`tests/docs/test_okf.py` checks both.

## Branches and commits

Work happens on a branch and reaches `main` through a pull request. Commit messages follow
Conventional Commits (`feat:`, `fix:`, `docs:`, ...).

## Documentation

Pages live in `docs/`; the site configuration is in `website/`. Shared theme tokens and styles
live in `docs/stylesheets/extra.css`, and the self-hosted display font files live in
`docs/assets/fonts/` so the site makes no runtime requests to external hosts. `tests/docs/`
checks that:

- relative links resolve;
- every problem type has its heading and exit code in `problems.md`;
- every command and option appears in `USAGE.md`;
- the newest version in `CHANGELOG.md` is the version in `pyproject.toml`;
- every `musectl` and `mctl` line in a shell code block parses;
- final releases ship a `docs/LIVE_VERIFICATION_v<version>.md` whose `## Results` table has a row
  for every leaf command.

Build the site strictly, into a folder outside the checkout:

```sh
uvx --with-requirements website/requirements.txt mkdocs build --strict -f website/mkdocs.yml -d ../musectl-site
```

Serve a live preview while editing pages or styles:

```sh
uvx --with-requirements website/requirements.txt mkdocs serve -f website/mkdocs.yml -a 127.0.0.1:8000
```

Serve the built output as static files:

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory ../musectl-site
```

`website/requirements.txt` is generated from `website/requirements.in`:

```sh
uv pip compile --universal --generate-hashes --python-version 3.12 website/requirements.in -o website/requirements.txt
```

## See also

- [Testing](TESTING.md)
- [Architecture](ARCHITECTURE.md)
- [Security](SECURITY.md)

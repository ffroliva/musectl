# Release Protocol

`develop` is the integration and default branch; `main` holds releases. A release is started by
pushing a signed, annotated `vX.Y.Z` tag. `.github/workflows/release.yml` then runs.

## Policy

- Pre-release tags use the PEP 440 forms `vX.Y.ZaN`, `vX.Y.ZbN` and `vX.Y.ZrcN`, for example
  `v0.3.0rc1`. Final release tags use `vX.Y.Z`.
- A pushed release tag is never rewritten, and a published version number cannot be reused. If a
  release is wrong, the next version carries the correction.

## One-time setup for a new public repository

A maintainer completes these steps once, in this order, before the first release:

1. Push the first commit as `main` and `develop` together:

   ```bash
   git push origin HEAD:refs/heads/main HEAD:refs/heads/develop
   ```

2. Make `develop` the default branch.
3. Create the `pypi` environment with a required reviewer, and limit its deployments to tags
   matching `v*`.
4. On PyPI, change the Trusted Publisher's workflow from `publish.yml` to `release.yml`, with the
   environment `pypi`.
5. Add rulesets:
   - on `develop`, require a pull request and the required check `Lint, types and tests` (the CI
     verdict);
   - on `main`, require a pull request and the required checks: `Lint, types and tests` (the CI
     verdict) and the main-base guard;
   - on `develop` and `main`, block force pushes;
   - on `v*` tags, allow only maintainers to create them;
   - on `develop` and `main`, require signed commits.
6. Register the release signing key on GitHub as a signing key, not only as an authentication
   key, so that GitHub shows signed tags and commits as verified.

## What the workflow does

1. Refuses a lightweight or unsigned tag, and a tag that does not match `project.version` in
   `pyproject.toml` after the leading `v` is removed.
2. Runs the tests, builds the wheel, the source distribution and the Claude Desktop bundle
   `musectl.mcpb` from `mcpb/`, and exports a CycloneDX JSON SBOM (`musectl.cdx.json`) of runtime
   dependencies from `uv.lock`, in a job that can only read the repository.
3. Publishes the wheel and the source distribution to PyPI through Trusted Publishing, with
   attestations, from a job that runs no code from the repository or its dependencies.
4. Attests `musectl.mcpb` with GitHub build provenance in a separate job that runs no code from
   the repository or its dependencies.
5. After the PyPI publish and bundle attestation succeed, creates the GitHub Release with the
   wheel, the source distribution, `musectl.mcpb` and `musectl.cdx.json` attached. Neither the
   bundle nor the SBOM reaches PyPI. A tag with an `a`, `b` or `rc` suffix is marked as a
   pre-release.
6. For a final release only, calls `.github/workflows/mcp-registry.yml`, which publishes
   `server.json` to the Official MCP Registry. A pre-release never becomes the registry listing.

Every publishing and attestation job is skipped when the repository is private.

## Release checklist

1. Create the release branch from an up-to-date `develop`:

   ```bash
   git fetch origin
   git switch -c chore/release-vX.Y.Z origin/develop
   ```

2. Set the version in `pyproject.toml` and at every other version site, then run `uv lock`.
   `tests/test_release_versions.py` fails if they disagree:
   - both version fields in `server.json`;
   - `version` in `mcpb/manifest.json`;
   - `version` and the `musectl==` pin in `mcpb/pyproject.toml`;
   - `version` in `plugins/musectl/.claude-plugin/plugin.json` and `.codex-plugin/plugin.json`.
3. Move the `[Unreleased]` entries in [CHANGELOG.md](CHANGELOG.md) to a dated release section.
   Update [KNOWN_ISSUES.md](KNOWN_ISSUES.md), marking each "Resolved, unreleased" entry
   "Resolved in X.Y.Z", and any measured figures in [README.md](README.md) and its two translations.
4. When a user-visible claim changed (a length, a format, a command, a platform or a limit),
   refresh the descriptions that PyPI and the registries show. PyPI takes `README.md` and the
   `description` in `pyproject.toml`; the Official MCP Registry takes `server.json`; the bundle
   and the plugins take `mcpb/manifest.json`, the two `plugin.json` files and
   `.claude-plugin/marketplace.json`. A published version keeps its description, so the change
   goes in before the tag.
5. Run the local checks:

   ```bash
   uv sync
   uv run pytest --cov -n 4
   uv run ruff check .
   uv run ruff format --check .
   uv run pyright
   uv run pip-audit --skip-editable
   uv run zizmor .
   uv run python scripts/ci/check_commit_trailers.py
   uv build
   ```

6. Run the live suite and record its results in `docs/LIVE_VERIFICATION_vX.Y.Z.md`. Only the
   account owner runs it, because generations spend quota. A final release requires the
   complete record; a release candidate is exempt from that gate. See
   [docs/TESTING.md](docs/TESTING.md).
7. Commit the release preparation. Name every changed file, including the new live record; a
   release candidate without a record leaves it out:

   ```bash
   git add pyproject.toml uv.lock server.json mcpb/manifest.json mcpb/pyproject.toml \
     plugins/musectl/.claude-plugin/plugin.json .codex-plugin/plugin.json \
     .claude-plugin/marketplace.json \
     CHANGELOG.md KNOWN_ISSUES.md README.md README.pt-BR.md README.zh-CN.md docs/LIVE_VERIFICATION_vX.Y.Z.md
   git commit -S -m "chore(release): vX.Y.Z"
   ```

8. Push the release branch and start CI on it by hand. A push to a release branch starts no CI
   run by itself; the manual run checks macOS before the merge. Do not tag until the run for the
   release commit is green:

   ```bash
   git push -u origin chore/release-vX.Y.Z
   gh workflow run ci.yml --ref chore/release-vX.Y.Z
   gh run list --workflow ci.yml --branch chore/release-vX.Y.Z --limit 1
   gh run watch <run-id> --exit-status
   ```

9. Create a signed annotated tag on the release branch head and confirm that it carries a
   signature. The signing key must be registered with the GitHub account: the release workflow
   stops unless GitHub reports the signature as valid.

   ```bash
   git tag -s vX.Y.Z -m "vX.Y.Z"
   git cat-file -p vX.Y.Z
   ```

10. Obtain the release owner's explicit go-ahead, then push the tag. The push starts the release
    workflow and cannot be undone:

    ```bash
    git push origin vX.Y.Z
    ```

    Wait for the `Release` run to succeed and confirm the package on
    <https://pypi.org/project/musectl/> and the release on
    <https://github.com/ffroliva/musectl/releases>.

11. Open a pull request from the release branch into `main`. The main-base guard accepts only
    `chore/release-*` and `hotfix/*` branches. Merge it with a merge commit, never a squash, so
    `main` keeps the integration history:

    ```bash
    gh pr create --base main --head chore/release-vX.Y.Z --title "chore(release): vX.Y.Z"
    gh pr merge <number> --merge --delete-branch
    ```

12. Back-merge `main` into `develop`. From the moment the tag is pushed, every new run of the
    required check on another pull request into `develop` fails until this is done; a result from
    before the tag stays green. Afterwards, update the open pull requests from `develop`:
    re-running their check tests the old merge commit. `develop` accepts changes only through
    pull requests, so the back-merge is a pull request from `main` into `develop`, merged with a
    merge commit. A squash would leave `main` outside the history of `develop`:

    ```bash
    gh pr create --base develop --head main --title "chore: back-merge main (vX.Y.Z) into develop"
    gh pr merge <number> --merge
    ```

## If the workflow fails before the PyPI upload

Nothing is published, but the tag stays, so the required check holds back `develop`. Merge the
release branch into `develop` through a pull request with a merge commit, and leave `main` as it
is. The correction then goes into `develop` and is released under the next version.

## If the workflow fails after the PyPI upload

The files are already public and the version cannot be uploaded again. The PyPI upload, the
GitHub Release and the registry publish are separate jobs, so re-run only the failed jobs and
the ones after them:

```bash
gh run rerun <run-id> --failed
```

If the registry publish still has to run on its own, dispatch it against the tag. Dispatching a
branch would publish the `server.json` that branch carries.

```bash
gh workflow run mcp-registry.yml --ref vX.Y.Z -f version=X.Y.Z
```

## Withdrawing a release

A pushed release tag is never rewritten and a published version number cannot be reused. When a
published release is defective:

1. Yank the version on PyPI with a short reason rather than deleting the files.
   - A yank causes installers such as `pip` and `uv` to skip that version when resolving unpinned
     or ranged requirements (for example `musectl` or `musectl>=0.4`).
   - A yank does not delete the files, does not block installations pinned to the exact version
     (`musectl==X.Y.Z`), does not roll back existing installations, and does not change the
     GitHub Release, the git tag, `musectl.mcpb` or the Official MCP Registry listing.
2. Update the GitHub Release notes to warn users and point to the replacement release.
3. Ship the correction under the next version number using the normal release checklist. For a
   final release, publishing the next final version also updates the Official MCP Registry
   listing.

### Downgrading across a history schema change

`history.db` stores its schema version in SQLite `PRAGMA user_version` (`VERSION` in
`src/musectl/adapters/history_sqlite.py`). When an older version of `musectl` opens a
`history.db` written or migrated by a newer schema version, `_migrate()` refuses it with
`invalid-input` ("history database schema version N is newer than supported version M") without
modifying the file. Reading history (`history list`, `history show`) and clearing it
(`history clear --yes`) fail with `invalid-input`. In version 0.4.0 and earlier a generation still
runs: it prints a warning and leaves no record, so the duplicate guard and the spend cap do not
count it. Later versions refuse the generation before anything is sent.

Users who downgrade to an older version across a schema bump can either upgrade once the fixed
release is published, run temporarily with `MUSECTL_HISTORY=off`, or move or remove `history.db`
(and any `-wal`, `-shm` and `-journal` sidecar files) in the profile folder.

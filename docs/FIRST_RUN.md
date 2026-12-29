# First run on macOS and Linux

> Historical record from 2026-12-19, source version 0.4.0rc1. The current stable
> release is [0.5.0](https://github.com/ffroliva/musectl/releases/tag/v0.5.0) on
> [PyPI](https://pypi.org/project/musectl/); live macOS and Linux operation is
> still unverified, as the [capability summary](CAPABILITIES.md) states.

What has been run on the platforms other than Windows. Live behaviour against muse.ai is recorded
in the [live verification records](INDEX.md) and has been measured on Windows only. Issue
[#39](https://github.com/ffroliva/musectl/issues/39) closed on the non-live CI verification
recorded below (wheel build and install, Chromium download and headless launch, and the non-live
test suite); live sign-in, reads and generation against muse.ai were not run and remain unverified.

## 2026-12-19

Source: commit `dba0752`, version 0.4.0rc1,
[CI run 50536801730](https://github.com/ffroliva/musectl/actions/runs/50536801730). Each job
starts from a fresh GitHub-hosted runner with no restored package cache for the install steps.
The browser launch ran on Python 3.12; `uv tool install` used the interpreter `uv` chose. The tests
ran on Python 3.12.10 on macOS and 3.14.4 on Linux. No step contacts muse.ai.

| Step | macOS (`macos-26-arm64`, image 20261215.0569.1) | Linux (`ubuntu-26.04`, image 20261214.36.1) |
|---|---|---|
| Build the wheel from the commit | Passed | Passed |
| Download Chromium (`playwright==1.65.3`) | Passed | Passed |
| Launch headless Chromium from the installed wheel and close it | Passed | Passed |
| `uv tool install` of the wheel, then `musectl --version`, `mctl --version` and `musectl docs` | Passed | Passed |
| Tests that do not contact muse.ai | Passed | Passed |

The tests include the POSIX permission checks: the home folder ends at mode `0700` and
`session.json` at `0600`.

The runner images already ship the system libraries Chromium needs. A minimal Linux install may
need `playwright install --with-deps chromium`.

## Not run

On neither platform:

- `musectl auth login` with a display, or `musectl auth status`;
- `musectl credits`, or any other command that reads from muse.ai;
- speech, image or video generation;
- installation of the published package from PyPI.

These stay unverified until a person runs them with their own account.

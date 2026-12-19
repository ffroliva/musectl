# First run on macOS and Linux

What has been run on the platforms other than Windows. Live behaviour against muse.ai is recorded
in the [live verification records](INDEX.md) and has been measured on Windows only.

## 2026-12-19

Source: commit `5c3480a`, version 0.4.0rc1,
[CI run 50532522205](https://github.com/ffroliva/musectl/actions/runs/50532522205). Each job
starts from a fresh GitHub-hosted runner. The install steps used Python 3.12; the tests ran on
Python 3.15.3 on macOS and 3.14.4 on Linux. No step contacts muse.ai.

| Step | macOS (`macos-26-arm64`, image 20261215.0569.1) | Linux (`ubuntu-26.04`, image 20261214.36.1) |
|---|---|---|
| Build the wheel from the commit | Passed | Passed |
| Download Chromium (`playwright==1.65.3`) | Passed | Passed |
| Launch headless Chromium from the installed wheel and close it | Passed | Passed |
| `musectl --version` and `musectl docs` | Passed | Passed |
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

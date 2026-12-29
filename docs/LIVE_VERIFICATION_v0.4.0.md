# Live verification - v0.4.0

> Historical record for musectl 0.4.0. The current stable release is
> [0.5.0](https://github.com/ffroliva/musectl/releases/tag/v0.5.0) on
> [PyPI](https://pypi.org/project/musectl/); start from the [live verification
> summary](LIVE_VERIFICATION.md) and the [capability summary](CAPABILITIES.md) for what is
> current.

What was run against the live site for this release, what was measured, and what is not verified.

## Environment

**Date:** 2026-12-24. **Platform:** Windows 11. **Account:** one, on the Muse Free plan.
**Build:** the 0.4.0 release source (`musectl --version` prints `musectl 0.4.0`), run with
`uv run` from the release branch, with `MUSECTL_HOME` pointed at a temporary folder.

The whole live suite ran once in full. `image t2i` and `image i2i` then ran again, after a
correction to the image reader and in a second signed-in session. The correction changes only how
the picture is found in the viewer, so the other rows were not run again.

## Summary

| Run | Tests | Result |
|---|---|---|
| Whole live suite | 52 | 50 passed, 2 failed (`image t2i`, `image i2i`), 654 s |
| Image commands after the correction | 2 | 2 passed, 39 s |

Two earlier starts of the suite ended at the sign-in and sent no prompt. In the first, nobody
signed in within five minutes, and `auth login` ended as `login-timeout`. The second is described
under [Known issues found](#known-issues-found).

## Results

Seconds are the durations of the live tests, which run the command inside the test process.

| Command | Seconds | Result |
|---|---|---|
| `auth login` | 47.5 | Passed: a person signed in, and the session was saved with the expected cookie domains |
| `auth status` | 2.4 | Passed: signed in |
| `auth logout` | 0.1 | Passed: the session of the temporary home was removed |
| `auth list` | 0.1 | Passed, together with `auth use`; offline, with two local profiles |
| `auth use` | 0.1 | Passed: the chosen profile is the one `auth list` shows |
| `config list` | 0.2 | Passed; one test runs the five `config` commands, offline |
| `config get` | 0.2 | Passed in the same test |
| `config set` | 0.2 | Passed in the same test |
| `config unset` | 0.2 | Passed in the same test |
| `config path` | 0.2 | Passed in the same test |
| `chat list` | 2.2 | Passed |
| `chat media` | 2.5 | Passed |
| `chat show` | 4.7 | Passed. The main chat read by its id is cached once, 4.4 s |
| `chat sync` | 6.2 | Passed with `--all` |
| `chat send` | 9.8 | Passed: one prompt sent, one reply read |
| `search` | 0.04 | Passed over the cache |
| `credits` | 6.9 | Passed: plan, weekly percentage and reset time |
| `settings show` | 8.2 | Passed |
| `settings set` | 32.6-33.1 | Passed: the theme and the voice were each changed and set back |
| `voice tts` | 20.9 | Passed: MP3. With `--timings`, 21.4 s. In a new side chat and then in the same one, 39.1 s for both. Transcripts of the four clips match the requested text |
| `voice timings-model` | 15.3 | Passed |
| `voice list` | 2.7 | Passed |
| `voice custom create` | 0.1 | Passed; one test saves, lists and deletes a voice, with nothing sent |
| `voice custom list` | 0.1 | Passed in the same test |
| `voice custom delete` | 0.1 | Passed in the same test |
| `image t2i` | 20.0 | Passed on the second run: WebP 1920x1280, 160,580 bytes; the picture shows what the prompt asks for. The first run failed; see [Known issues found](#known-issues-found) |
| `image i2i` | 18.9 | Passed on the second run: WebP 2000x1040, 205,534 bytes; the reference picture with the requested flower added. The first run failed for the same reason |
| `video t2v` | 156.2 | Passed: MP4, H.264 + AAC, 1280x720, 10 s; the clip matches the prompt |
| `video i2v` | 70.6 | Passed: MP4, H.264 + AAC, 1280x720, 5 s; the clip matches the prompt |
| `video r2v` | 68.1 | Passed: MP4, H.264 + AAC, 1280x720, 5 s; the clip matches the prompt |
| `docs` | 0.04 | Passed, offline |
| `feed sync` | 2.4 | Passed |
| `feed show` | 0.1 | Passed over the cache |
| `files ls` | 3.0 | Passed |
| `files get` | 6.7 | Passed |
| `library list` | 2.8-4.8 | Passed for images, videos, audio, documents and spaces. The podcasts view is refused with exit 2 |
| `library get` | 8.4 | Passed |
| `history list` | 0.04 | Passed, offline |
| `history show` | 0.1 | Passed, offline |
| `history clear` | 0.04 | Passed, offline |
| `mcp run` | 8.4 | Passed: the read tools over a stdio session |
| `mcp setup` | 2.8 | Passed: the written entry starts a server |
| `telemetry status` | 0.02 | Passed; one test runs the four `telemetry` commands, offline |
| `telemetry show` | 0.02 | Passed in the same test |
| `telemetry on` | 0.02 | Passed in the same test |
| `telemetry off` | 0.02 | Passed in the same test |

## Quota

After all runs the weekly usage stood at 10% on the Free plan. The percentage before the runs was
not recorded, so the cost of the suite is unknown.

## Known issues found

- `image t2i` and `image i2i` ended with exit code 44 and saved no file. The first opening of the
  muse.ai viewer shows a full-size preview and then replaces it, and the reader took the preview.
  Fixed in this release and run again live; see
  [OKF-008](okf/008-image-and-video-results.md).
- One `auth login` saved the session but could not read the account, so the check for duplicate
  profiles did not run. The cause is unknown, and it did not happen again in two later sign-ins.
  The warning now names the kind of failure.

## Not verified

- Two profiles signed in to two different accounts.
- The end of a run on a used-up quota.
- A style in a two-speaker `voice tts`.
- macOS and Linux against the live site; plans other than Free.

The site can change at any time; commands then fail, usually with exit code 43, rather than
guess.

## Pre-tag gates

| Gate | Result |
|---|---|
| Test suite with coverage | 3,804 passed, 5 skipped; line and branch coverage 98%; run in three parallel parts, the slowest 87 s |
| `ruff check`, `ruff format --check` | No findings |
| `pyright` | 0 errors |
| `pip-audit --skip-editable` | No known vulnerabilities |
| `zizmor` | No findings |
| `uv build` | Wheel and source archive built for 0.4.0 |

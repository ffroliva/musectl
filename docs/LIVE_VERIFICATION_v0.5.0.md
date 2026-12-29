# Live verification - v0.5.0

> Record for musectl 0.5.0, the current stable release on
> [PyPI](https://pypi.org/project/musectl/). Later development work is not covered here; the
> [live verification summary](LIVE_VERIFICATION.md) and the [capability
> summary](CAPABILITIES.md) name what is current, and the [live validation
> plan](LIVE_VALIDATION_PLAN.md) covers the gaps below.

What was run against the live site for this release, what was measured, and what is not verified.

## Environment

**Date:** 2026-12-28. **Platform:** Windows 11. **Account:** one, on the Muse Free plan.
**Build:** the 0.5.0 release source (`musectl --version` prints `musectl 0.5.0`), run with
`uv run` from the release branch, with `MUSECTL_HOME` pointed at a temporary folder. The run started
from a copy of a saved session (`MUSECTL_LIVE_REUSE_SESSION=1`), so nobody signed in.

A run of the development source took place earlier the same day, with a sign-in by a person. Between
the two sources, the lock, the duplicate guard, the spend limits and one message of `auth login`
changed. The rows of `auth login` and `video t2v` name that run where they rely on it.

## Summary

| Run | Tests | Result |
|---|---|---|
| Development source, whole live suite | 52 | 50 passed, 2 failed (`auth login` could not read the account after saving the session; `image i2i` returned PNG where the test asked for WebP), 654 s |
| Release source, whole live suite | 52 | 48 passed, 3 failed (`voice tts --timings`, `video t2v`, `video i2v`), 1 skipped (`auth login`), 1,911 s |
| Release source, the two cases that had sent nothing, and `voice timings-model` again | 3 | 3 passed, 381 s |

## Results

Seconds are the durations of the live tests, which run the command inside the test process.

| Command | Seconds | Result |
|---|---|---|
| `auth login` | 35.5 | Passed in the development run: a person signed in and the session was saved in its protected form; the account could not be read (`network`). Not repeated on the release source |
| `auth status` | 2.6 | Passed: signed in, by the browser and by the Noise transport |
| `auth logout` | 0.3 | Passed: the copied session was removed |
| `auth list` | 0.8 | Passed, together with `auth use`; offline, with two local profiles |
| `auth use` | 0.8 | Passed: the chosen profile is the one `auth list` shows |
| `config list` | 0.6 | Passed; one test runs the five `config` commands, offline |
| `config get` | 0.6 | Passed in the same test |
| `config set` | 0.6 | Passed in the same test |
| `config unset` | 0.6 | Passed in the same test |
| `config path` | 0.6 | Passed in the same test |
| `chat list` | 2.5 | Passed |
| `chat media` | 3.7 | Passed |
| `chat show` | 5.8 | Passed. The main chat read by its id is cached once, 5.3 s |
| `chat sync` | 6.4 | Passed with `--all` |
| `chat send` | 13.8 | Passed: one prompt sent, one reply read |
| `search` | 0.1 | Passed over the cache |
| `credits` | 39.6 | Passed: plan, weekly percentage and reset time |
| `settings show` | 20.7 | Passed |
| `settings set` | 58.6-71.6 | Passed: the theme and the voice were each changed and set back |
| `voice tts` | 21.4 | Passed: MP3. In a new side chat and then in the same one, 62.5 s for both. With `--timings`, refused before sending in the first run because the optional extra was not installed; passed in the second run |
| `voice timings-model` | 4.2 | Passed |
| `voice list` | 2.9 | Passed |
| `voice custom create` | 0.2 | Passed; one test saves, lists and deletes a voice, with nothing sent |
| `voice custom list` | 0.2 | Passed in the same test |
| `voice custom delete` | 0.2 | Passed in the same test |
| `image t2i` | 22.7 | Passed: WebP 1920x1280, 217,350 bytes |
| `image i2i` | 30.3 | Passed: PNG 2000x1040, 823,635 bytes |
| `video t2v` | 76.9 | Passed in the development run: MP4 saved. Failed on the release source: `generation-timeout` after 1,200 s; see [Known issues found](#known-issues-found) |
| `video i2v` | 322.9 | Passed in the second run: MP4, H.264 + AAC, 1280x720, 5 s, 4,446,075 bytes. In the first run it was refused as `busy` before sending; see [Known issues found](#known-issues-found) |
| `video r2v` | 230.3 | Passed: MP4, H.264 + AAC, 1280x720, 5 s, 5,436,340 bytes |
| `docs` | 0.1 | Passed, offline |
| `feed sync` | 3.0 | Passed |
| `feed show` | 0.1 | Passed over the cache |
| `files ls` | 3.3 | Passed |
| `files get` | 7.1 | Passed |
| `library list` | 3.3-5.2 | Passed for images, videos, audio, documents and spaces. The podcasts view is refused with exit 2 |
| `library get` | 8.8 | Passed |
| `history list` | 0.1 | Passed, offline |
| `history show` | 0.3 | Passed, offline |
| `history clear` | 0.1 | Passed, offline |
| `mcp run` | 16.1 | Passed: the read tools over a stdio session |
| `mcp setup` | 5.8 | Passed: the written entry starts a server |
| `telemetry status` | 0.1 | Passed; one test runs the four `telemetry` commands, offline |
| `telemetry show` | 0.1 | Passed in the same test |
| `telemetry on` | 0.1 | Passed in the same test |
| `telemetry off` | 0.1 | Passed in the same test |

## Quota

The weekly usage before and after the runs was not recorded, so the cost of the suite is unknown.

## Known issues found

- `video t2v` ended as `generation-timeout` after 1,200 s and saved no file. About 20 minutes after the
  prompt, Muse answered in the chat that its video service had produced no playable MP4. The prompt was
  sent once and not again.
- `video i2v` was then refused with `busy` before anything was sent, because Muse was still answering
  the earlier prompt.
- The first `auth login` saved the session but could not read the account, as once in 0.4.0. The cause is
  unknown. The limits then count the runs of every profile until the account is read.

## Not verified

- A sign-in on the release source itself.
- A refusal by the duplicate guard or the spend cap against the live site; both are tested offline.
- Two profiles signed in to two different accounts.
- The end of a run on a used-up quota.
- A style in a two-speaker `voice tts`.
- macOS and Linux against the live site; plans other than Free.

The site can change at any time; commands then fail, usually with exit code 43, rather than
guess.

## Pre-tag gates

| Gate | Result |
|---|---|
| Test suite with coverage | Run in three parallel parts: 4,041 passed, 5 skipped, 2 failed; line and branch coverage 98%. One failure was the missing live record. The other, a sign-in test with a 5 s page limit, did not occur in a second run of its part under less load (763 passed, 3 skipped) |
| `ruff check`, `ruff format --check` | No findings |
| `pyright` | 0 errors |
| `pip-audit --skip-editable` | No known vulnerabilities |
| `zizmor` | No findings |
| `uv build` | Wheel and source archive built for 0.5.0 |

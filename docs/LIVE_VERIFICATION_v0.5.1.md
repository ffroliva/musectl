# Live verification - v0.5.1

What was run against the live site for this release, what was measured, and what is not verified.

## Environment

**Date:** 2026-12-30. **Platform:** Windows 11. **Account:** one, on the Muse Free plan.
**Build:** the 0.5.1 release source (`musectl --version` prints `musectl 0.5.1`), run with `uv run`
from the release branch, with a temporary home. The first two runs started from a copy of a saved
session (`MUSECTL_LIVE_REUSE_SESSION=1`); in the third a person signed in.

0.5.1 changes how the configuration is read and starts Chromium with its sandbox on Windows and macOS.
The code that sends prompts and collects files is the code of 0.5.0.

## Summary

| Run | Tests | Result |
|---|---|---|
| Whole live suite without the three video generations | 49 | 46 passed, 2 failed (`library list --view images`, `voice tts --timings`), 1 skipped (`auth login`), 373 s |
| Every `library list` view, `voice timings-model` and `voice tts --timings` again, with the `timings` extra installed | 8 | 8 passed, 55 s |
| `auth login`, `auth status` and `auth logout`, with a sign-in by a person | 3 | 2 passed, 1 failed (`auth login` saved the session but could not read the account), 23 s |

## Results

Seconds are the durations of the live tests, which run the command inside the test process.

| Command | Seconds | Result |
|---|---|---|
| `auth login` | 18.9 | A person signed in, the session was saved, and `auth status` accepted it. The test failed on a warning: the account could not be read (`network`); see [Known issues found](#known-issues-found) |
| `auth status` | 2.7 | Passed: signed in by the browser; over the Noise transport 2.4 s |
| `auth logout` | 0.2 | Passed: the copied session was removed |
| `auth list` | 0.4 | Passed, together with `auth use`; offline, with two local profiles |
| `auth use` | 0.4 | Passed: the chosen profile is the one `auth list` shows |
| `config list` | 0.4 | Passed; one test runs the five `config` commands, offline |
| `config get` | 0.4 | Passed in the same test |
| `config set` | 0.4 | Passed in the same test |
| `config unset` | 0.4 | Passed in the same test |
| `config path` | 0.4 | Passed in the same test |
| `chat list` | 2.7 | Passed |
| `chat media` | 3.1 | Passed |
| `chat show` | 5.5 | Passed. The main chat read by its id is cached once, 4.9 s |
| `chat sync` | 5.7 | Passed with `--all` |
| `chat send` | 14.1 | Passed: one prompt sent, one reply read |
| `search` | 0.1 | Passed over the cache |
| `credits` | 16.3 | Passed: plan, weekly percentage and reset time |
| `settings show` | 10.5 | Passed |
| `settings set` | 51.5-53.1 | Passed: the theme and the voice were each changed and set back |
| `voice tts` | 22.0 | Passed: MP3. In a new side chat and then in the same one, 45.8 s for both. With `--timings`, refused before sending in the first run because the optional extra was not installed; passed in the second run, 30.8 s |
| `voice timings-model` | 4.7-5.7 | Passed in both runs |
| `voice list` | 2.7 | Passed |
| `voice custom create` | 0.2 | Passed; one test saves, lists and deletes a voice, with nothing sent |
| `voice custom list` | 0.2 | Passed in the same test |
| `voice custom delete` | 0.2 | Passed in the same test |
| `image t2i` | 28.0 | Passed |
| `image i2i` | 28.8 | Passed |
| `video t2v` | - | Not repeated: the weekly video limit of the account was reached. The generation code is unchanged since 0.5.0; see [Not verified](#not-verified) |
| `video i2v` | - | Not repeated: the weekly video limit of the account was reached. The generation code is unchanged since 0.5.0; see [Not verified](#not-verified) |
| `video r2v` | - | Not repeated: the weekly video limit of the account was reached. The generation code is unchanged since 0.5.0; see [Not verified](#not-verified) |
| `docs` | 0.1 | Passed, offline |
| `feed sync` | 3.1 | Passed |
| `feed show` | 0.1 | Passed over the cache |
| `files ls` | 2.7 | Passed |
| `files get` | 7.0 | Passed |
| `library list` | 3.2-5.9 | Passed for images, videos, audio, documents and spaces. The images view ended with exit 42 in the first run and passed in the second; see [Known issues found](#known-issues-found). The podcasts view is refused with exit 2 |
| `library get` | 8.7 | Passed |
| `history list` | 0.1 | Passed, offline |
| `history show` | 0.2 | Passed, offline |
| `history clear` | 0.1 | Passed, offline |
| `mcp run` | 13.6 | Passed: the read tools over a stdio session |
| `mcp setup` | 4.7 | Passed: the written entry starts a server |
| `telemetry status` | 0.1 | Passed; one test runs the four `telemetry` commands, offline |
| `telemetry show` | 0.1 | Passed in the same test |
| `telemetry on` | 0.1 | Passed in the same test |
| `telemetry off` | 0.1 | Passed in the same test |

## Quota

The weekly usage before and after the runs was not recorded, so the cost of the suite is unknown.

## Known issues found

- `library list --view images` ended once with exit 42, which stands for a site that cannot be reached or
  a limited request rate. The run did not record which of the two it was. The same command passed in the
  second run.
- `auth login` saved the session but could not read the account, as in 0.4.0 and 0.5.0. The cause is
  unknown ([issue 153](https://github.com/ffroliva/musectl/issues/153)). The limits then count the runs of every profile until the account is read.

## Not verified

- The three video generations on this release. Their last live results are in the
  [0.5.0 record](LIVE_VERIFICATION_v0.5.0.md).
- The Chromium sandbox on macOS.
- macOS and Linux against the live site; plans other than Free.
- Two profiles signed in to two different accounts.

The site can change at any time; commands then fail, usually with exit code 43, rather than
guess.

## Pre-tag gates

| Gate | Result |
|---|---|
| Test suite with coverage | 4,063 passed, 5 skipped; line and branch coverage 98% |
| `ruff check`, `ruff format --check` | No findings |
| `pyright` | 0 errors |
| `pip-audit --skip-editable` | No known vulnerabilities |
| `zizmor` | No findings |
| `uv build` | Wheel and source archive built for 0.5.1 |

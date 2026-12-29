# Live verification - v0.3.0

> Historical record for musectl 0.3.0. The current stable release is
> [0.5.0](https://github.com/ffroliva/musectl/releases/tag/v0.5.0) on
> [PyPI](https://pypi.org/project/musectl/); start from the [live verification
> summary](LIVE_VERIFICATION.md) and the [capability summary](CAPABILITIES.md) for what is
> current.

What was run against the live site for this release, what was measured, and what is not verified.

## Environment

**Date:** 2026-12-15. **Platform:** Windows 11, Python 3.13. **Account:** one, on the Muse Free
plan. **Build:** the 0.3.0 release source (`musectl --version` prints `musectl 0.3.0`), run with
`uv run` from the release branch. Commands that send nothing ran with `MUSECTL_HOME`,
`CODEX_HOME` and `APPDATA` pointed at empty temporary folders.

The generation commands and the MCP session ran on the release source before the last merge into
it. That merge changes only how `chat show`, `chat sync` and `musectl_show_transcript` read the
name `main`, and which `--since` values `chat media` accepts; both were run again live after it.
Every other row below ran on the final release source.

## Summary

| Change in 0.3.0 | Surface | Verified live? | Cost |
|---|---|---|---|
| Noise transport and `--transport` | CLI | Yes: reads over Noise; generation refuses `noise` with exit 2 | none |
| `chat list`, `show`, `sync`, `sync --all`, cache | CLI, MCP | Yes | none |
| `search` over the cache | CLI, MCP | Yes | none |
| `chat media` list and download | CLI, MCP | Yes | none |
| `library list`, `library get` | CLI, MCP | Yes, every view | none |
| `files ls`, `files get` | CLI, MCP | Yes | none |
| `feed sync`, `feed show` | CLI, MCP | Yes | none |
| `auth status` wording over Noise with no session | CLI | Yes | none |
| Plain generation (step 0): `image t2i`, file opened | CLI | Yes | under 1 point |
| Generation tools | MCP | Yes, after the release | 3 points |
| Other generation commands | CLI | Yes | 8 points in all |
| `auth login` and the whole live suite | CLI, MCP | Yes, after the release, with a person signing in | 6 generation tests |

## Results

Each command ran once unless the row says otherwise. Seconds are wall-clock times, including the
start of the process. No failed command was run again with the same input.

| Command | Seconds | Result |
|---|---|---|
| `auth login` | under 300 | Passed in the whole live suite after the release: a person signed in, and the session was saved with the expected cookie domains. The other rows used the saved session from an earlier login |
| `auth status` | 3.7 | Passed: signed in, transport `noise`. With no session, exit 3 under `--transport noise` and under `auto`; the detail names a missing, unreadable or refused session |
| `auth logout` | n/a | Passed in the live suite, in an isolated home with no saved session; the real session was not logged out |
| `credits` | 7.7-10.9 | Passed: plan, weekly percentage, reset time and additional tokens. With no session, exit 3 |
| `chat list` | 3.5 | Passed: 2 conversations, the main chat first |
| `chat show` | 3.6 | Passed: 20 messages. `chat show main`: 3 of 3 asked, 3.5 s |
| `chat sync` | 3.6 | Passed: 200 messages saved. `chat sync main`: 200 saved, 3.9 s. `--all --max-chats 3`: 1 synced, 1 unchanged, 0 failed, 5.1 s |
| `chat media` | 3.8-9.3 | Passed: `--list` 86 items, `truncated` true; `--list --cached` 92 items, `unknown` null, 1.0 s; `--ext md --ext json` saved 3 files (7,360, 5,155 and 1,793 bytes) and the second run skipped all 3; `--since 2026-12-14` listed 33 items; `--since 20261214T9` exited 2 before any request |
| `search` | 1.0 | Passed: 20 hits from 3 cached conversations (see Known issues) |
| `library list` | 3.8-4.7 | Passed for images, videos, audio, documents (5 items each) and spaces (0 items). `podcasts` exits 2 as documented |
| `library get` | 5.2-6.6 | Passed for each view: WebP 408,868 bytes, MP4 5,772,059 bytes, MP3 76,772 bytes, text 85 bytes |
| `files ls` | 3.3 | Passed: 26 entries |
| `files get` | 4.8-5.0 | Passed: saved one file; the second run skipped it |
| `feed sync` | 3.7 | Passed: 1 new, 26 in all |
| `feed show` | 0.7 | Passed: 20 items, no network |
| `voice tts` | 20.0 | Passed: MP3, 3.48 s of speech, 76,772 bytes. A first run without `--voice` exited 2 before anything was sent |
| `image t2i` | 29.8 | Passed: WebP 2048x1152, 405,980 bytes; opened, and it shows the prompt |
| `image i2i` | 24.6 | Passed: WebP 2096x1184, 408,868 bytes, from the `t2i` picture; opened, and it shows the change asked for |
| `video t2v` | 60.3 | Passed: MP4, H.264 + AAC, 1280x720, 10.0 s, 12,949,773 bytes |
| `video i2v` | 49.4 | Passed: MP4, 1248x704, 10.0 s, 4,393,987 bytes |
| `video r2v` | 53.2 | Passed: MP4, 1248x704, 10.0 s, 5,772,059 bytes |
| `docs` | 0.6 | Passed: 15 topics; `docs usage` printed the page |
| `history list` | 0.7 | Passed in an empty home: no runs |
| `history clear` | 0.7 | Passed with `--yes`: 0 cleared |
| `telemetry status` | 0.6 | Passed |
| `telemetry off` | 0.6 | Passed: disabled |
| `telemetry on` | 0.6 | Passed: enabled again |
| `telemetry show` | 0.6 | Passed: this week's counters |
| `config path` | 0.5 | Passed |
| `config set` | 0.7 | Passed: `MUSECTL_TRANSPORT noise` stored |
| `config get` | 0.7 | Passed: printed the stored value; after `unset` it printed the default, `auto` |
| `config list` | 0.7 | Passed |
| `config unset` | 0.7 | Passed: removed |
| `mcp setup` | 0.7 | Passed for `--target codex` and `--target claude-desktop`, each into a temporary configuration |
| `mcp run` | 0.0-9.3 per call | Passed: see MCP tools |

### Live suite

`tests/e2e/test_live_commands.py` ran with `MUSECTL_LIVE=1`, without `test_auth_login`, in its
own empty home: 31 passed and 6 failed in 10.1 s. The six failures are the generation tests, which
stop with "run auth login first" when no session is saved; the same six commands passed on the
saved session (above).

After the release, the whole suite ran on the released source with a person signing in: 37 passed
and 1 failed in 643 s. `auth login` and the six generation tests passed. The failure was
`test_mcp_run_live_read_tools`, whose signed-in branch expected the `musectl_auth_status` reply
without the `transport` key that 0.3.0 adds; the test is corrected, and the tool's reply matches
the documentation.

### MCP tools

A client started `musectl mcp run` over standard input and output. `list_tools` returned 15
tools. Each read tool was called once: `musectl_auth_status`, `musectl_get_credits`,
`musectl_list_voices`, `musectl_docs`, `musectl_history`, `musectl_list_conversations` (live and
cached), `musectl_show_transcript` (live and cached), `musectl_list_chat_media`,
`musectl_list_library`, `musectl_list_files`, `musectl_show_feed` and `musectl_search`. All 14
calls returned without an error; the slowest, `musectl_get_credits`, took 9.3 s.

After the release, the three generation tools were called once each on the released source, in a
second session with a temporary output folder:

| Tool | Seconds | Result |
|---|---|---|
| `musectl_voice_tts` | 16.8 | MP3, 3.56 s of speech, 78,308 bytes |
| `musectl_generate_image` | 22.1 | WebP 2048x1152, 627,248 bytes |
| `musectl_generate_video` | 62.5 | MP4, H.264 + AAC, 1280x720, 10.0 s, 13,280,287 bytes |

## Quota

The session moved the weekly usage percentage from 59% to 67% on the Free plan; the additional
tokens did not change. The six generation commands account for the change. The three MCP
generation calls moved it from 67% to 70%.

## Known issues found

- `chat show main` sent `main` as a conversation id and failed with exit 43, and
  `chat show main --cached` returned no messages. Fixed in this release and run again live.
- `chat media --since` refused a plain date. Fixed in this release and run again live.
- Reading the main chat by its id stores it a second time in the cache, so `chat list --cached`
  lists it twice and `search` can return a message twice. Open; see
  [Known issues](https://github.com/ffroliva/musectl/blob/main/KNOWN_ISSUES.md).

## Not verified

- Two-speaker `voice tts`.
- The rate-limit stop of `chat media` and `chat sync --all`: Muse did not limit any request.
- The cause of the difference between the live (86) and cached (92) `chat media` lists.
- macOS and Linux; plans other than Free.

The site can change at any time; commands then fail, usually with exit code 43, rather than
guess.

## Pre-tag gates

| Gate | Result |
|---|---|
| Test suite with coverage | 2,802 passed, 4 skipped, 1 expected failure; line and branch coverage 98%; 122 s |
| `ruff check`, `ruff format --check` | No findings |
| `pyright` | 0 errors |
| `pip-audit --skip-editable` | No known vulnerabilities |
| `zizmor` | No findings |
| `uv build` | Wheel and source archive built for 0.3.0 |
| Documentation review | Three read-only reviews (completeness, cross-references, drift). One false statement (what `chat list` prints for the main chat) and the gaps they found were corrected before the release commit |

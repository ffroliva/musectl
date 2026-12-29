# Live verification - v0.2.0

> Historical record for musectl 0.2.0. The current stable release is
> [0.5.0](https://github.com/ffroliva/musectl/releases/tag/v0.5.0) on
> [PyPI](https://pypi.org/project/musectl/); start from the [live verification
> summary](LIVE_VERIFICATION.md) and the [capability summary](CAPABILITIES.md) for what is
> current.

What was run against the live site for this release, what was measured, and what is not verified.

## Results

**Date:** 2026-12-14. **Platform:** Windows 11. **Account:** one, on the Muse Free plan.
**Build:** a wheel of the 0.2.0 source, installed into a clean environment.

The live suite (`tests/e2e/test_live_commands.py`) ran once: 19 tests, 15 passed and 4 failed.
In the same session, on the same wheel, one picture was made through the MCP server and eleven
commands from [Recipes](RECIPES.md) ran once each. No failed command was run again. Where a
command ran in both, the Result column gives both outcomes.

| Command | Bytes | Format | Seconds | Quota before -> after | Result |
|---|---|---|---|---|---|
| `auth login` | n/a | n/a | 23.8 | n/a | Passed: a person signed in |
| `auth status` | n/a | n/a | 5.2 | n/a | Passed: signed in; exit 3 after the logout |
| `auth logout` | n/a | n/a | under 1 | n/a | Passed: removed the saved session |
| `credits` | n/a | n/a | 8.3 | 45% | The command succeeded; the suite test failed (see below) |
| `voice tts` | 71,934 | MP3 | 33.1 | 45% -> 46% | Passed in the suite and in three recipe commands |
| `image t2i` | 202,928 | WebP 1920x1280 | 30.0 | 46% -> 46% | Passed in the suite and in two recipe commands |
| `image i2i` | 446,906 and 246,858 | WebP 2000x1040 and 1152x2048 | 40.5 and 44.9 | 49% -> 49% | Suite test failed; two recipe commands passed |
| `video t2v` | 8,338,354 | MP4 H.264 + AAC 1280x720, 10.0 s | 64.1 | 46% -> 48% | Passed in the suite and in one recipe command |
| `video i2v` | 10,342,343 | MP4 1248x704, 10.0 s | 65.7 | 57% -> 59% | Suite test failed; one recipe command passed |
| `video r2v` | 6,287,034 and 9,858,159 | MP4 1248x704, 10.0 s | 62.2 and 66.2 | 52% -> 54% -> 57% | Suite test failed; two recipe commands passed |
| `docs` | n/a | n/a | under 1 | n/a | Passed |
| `history list` | n/a | n/a | under 1 | n/a | Passed |
| `history clear` | n/a | n/a | under 1 | n/a | Passed |
| `mcp run` | 170,242 | WebP 1920x1280 | 37.0 | 48% -> 48% | Passed: status, credits and one picture; an identical second request was refused as `duplicate-prompt` without being sent |
| `mcp setup` | n/a | n/a | 4.9 | n/a | Passed: the entry written to a temporary Codex configuration started a server |

`video r2v` was given `--aspect 16:9` in both recipe commands and returned 1248x704. `image t2i`
was given no `--aspect` in the suite and `--aspect 16:9` in the recipes (2048x1152).

### The four failures

- **`credits`:** the command exited 0 with the plan and the weekly percentage. The test expected a
  `status` member, which `credits` does not print. The test is corrected; the corrected test has
  not run live.
- **`image i2i`, `video i2v`, `video r2v`:** the suite's reference picture was a 1x1 pixel PNG of
  69 bytes. Each command ended `generation-timeout`, after 600 s for the image and 1200 s for each
  video, with weekly usage unchanged. The `image i2i` and `video i2v` prompts were looked up in the
  chat from another browser and were not there; the `video r2v` prompt was not looked up. The
  likely cause is the picture, which is not confirmed. With real pictures, the three commands
  succeeded on the same wheel. The suite now uses a real picture; that change has not run live.
  See [Known issues](https://github.com/ffroliva/musectl/blob/main/KNOWN_ISSUES.md).

### What was checked in the files

The speech files and the narrated video were transcribed on the machine, and the words matched
the prompts. Pictures and one frame of each video were looked at and showed what was asked.
Whether the two-speaker file uses two different voices was not checked. The `ffmpeg` narration
mix in the recipes produced a playable file.

## Earlier runs

The runs below were made under the tool's earlier name, `muse-media`, before its rename to
`musectl`, and before the later changes listed below. They are not results for the 0.2.0 build.

**Date:** 2026-12-13. **Platform:** Windows 11. **Account:** one, on the Muse Free plan.

### Method

Each command was run live against muse.ai three times. Every saved file was read with
`ffprobe`. The third round ran from a clean install of the built wheel. A command passed when
each of its three runs produced a new file of the requested kind.

### Measurements

| Command | Runs | Seconds | Result |
|---|---|---|---|
| `voice tts` (one voice) | 3 | 17-21 | MP3, 24 kHz mono, 2.9-3.3 s of speech |
| `voice tts` (two voices) | 3 | 17-21 | MP3, 24 kHz mono, 5.5-5.8 s |
| `image t2i` | 3 | 20-24 | WebP: 16:9 2048x1152, 9:16 1152x2048, 1:1 1600x1600 |
| `image i2i` | 3 | 25-37 | WebP 2048x1152 and 1152x2048; without `--aspect` one run gave 1184x2096 |
| `video t2v` | 3 | 49-53 | MP4, H.264 + AAC, 10.0 s: 1280x720 or 720x1280 |
| `video i2v` | 3 | 52-58 | MP4, 10.0 s: tall source 704x1248, wide source 1248x704 |
| `video r2v` | 3 | 52-56 | MP4, 10.0 s: 1280x720 or 720x1280 |

Video files were 4-12 MB and images 0.4-1.2 MB.

Without `--aspect`, one `video r2v` run gave 1248x704 and `video t2v` gave 1280x720.

### Release smoke

The `docs` command and the usage-error messages changed after the three rounds, along with how the
command line starts the browser adapter. A wheel built after those changes then ran `voice tts`,
`image t2i|i2i`, `video t2v|i2v|r2v`, `credits`, `auth status` and `auth logout` once each, all
successfully. The six generating commands each saved a new file that `ffprobe` read, and
`auth status` exited 3 after the logout.

Changes made after this run had not run live when it was recorded: the typo hints, the check of speech scripts for
emoji, the refusal of a link or an HTML entity in a prompt, the MP3 type check, the removal of a partly written file, the voice list page, the
wording of `not-logged-in`, the Playwright pin and a stricter rule for a chat message that shows less
than the prompt. A message that shows the whole prompt is matched as before.

## Quota

The 0.2.0 session moved the weekly usage percentage from 45% to 59%. Each speech or picture
command moved it by at most one point, and each video command by two or three points. These
figures are for the Free plan; other plans are unknown. `musectl credits` prints the plan, the
weekly percentage used, the reset time and the additional tokens.

## Not verified

- The MCP tools for speech, video, voices, docs and history: only status, credits and the image
  tool ran.
- `mcp setup` for clients other than a temporary Codex configuration.
- The origin check on captured media, which refuses a source from another origin than the
  page's: it is tested against the local copy of the page and has not run live.
- macOS and Linux.
- Plans other than Free.
- What muse.ai shows when it refuses a prompt or runs out of quota.
- Chat messages longer than 766 characters. If one is shown cut off, the run is matched only
  when it is the single new row whose shown text is the start of the prompt, and otherwise gives up.
- Markdown inside prompts beyond emphasis and backticks.
- `--version` and typo suggestions.

The site can change at any time; commands then fail, usually with exit code 43, rather than
guess.

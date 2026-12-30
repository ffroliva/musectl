<!-- mcp-name: io.github.ffroliva/musectl -->

<p align="center">
  <a href="https://ffroliva.github.io/musectl/"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/ffroliva/musectl/develop/docs/assets/logo-dark.png"><img src="https://raw.githubusercontent.com/ffroliva/musectl/develop/docs/assets/logo-light.png" alt="musectl (mctl)" width="320"></picture></a>
</p>

# musectl: Meta Muse CLI and MCP server for speech, images and video

> **`musectl` (short alias `mctl`) is an open-source command-line tool and MCP server for Meta Muse.** It produces speech (MP3), images (WebP) and video (MP4) with the user's own Muse account, from a terminal, a script or a coding agent, or through an MCP client. It generates through the [muse.ai](https://muse.ai) website in a headless Chromium, and reads chats, the Feed and the library over Muse's own encrypted connection (`hatch.metaaivm.com`). Install it with `uv tool install musectl`. It is an independent project, not affiliated with Meta.

A script or a coding agent can also talk to Muse: `musectl chat send "TEXT" --json` sends one text message to the Muse chat and returns the reply as JSON. See [Usage](https://github.com/ffroliva/musectl/blob/main/docs/USAGE.md#musectl-chat).

[![PyPI version](https://img.shields.io/pypi/v/musectl.svg)](https://pypi.org/project/musectl/)
[![Python versions](https://img.shields.io/pypi/pyversions/musectl.svg)](https://pypi.org/project/musectl/)
[![PyPI downloads](https://img.shields.io/pypi/dm/musectl.svg)](https://pypi.org/project/musectl/)
[![Quality gate](https://sonarcloud.io/api/project_badges/measure?project=ffroliva_musectl&metric=alert_status)](https://sonarcloud.io/summary/overall?id=ffroliva_musectl)
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=ffroliva_musectl&metric=coverage)](https://sonarcloud.io/summary/overall?id=ffroliva_musectl)
[![Glama score](https://glama.ai/mcp/servers/ffroliva/musectl/badges/score.svg)](https://glama.ai/mcp/servers/ffroliva/musectl)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/ffroliva/musectl/blob/main/LICENSE)
[![Status: beta](https://img.shields.io/badge/status-beta-blue.svg)](https://github.com/ffroliva/musectl/blob/main/ROADMAP.md)

**English** | [Português (Brasil)](https://github.com/ffroliva/musectl/blob/develop/README.pt-BR.md) | [简体中文](https://github.com/ffroliva/musectl/blob/develop/README.zh-CN.md)

The tool works on a signed-in Muse session, so Meta's terms apply to the account. Read the [DISCLAIMER](https://github.com/ffroliva/musectl/blob/main/DISCLAIMER.md) first.

<p align="center">
  <picture><source media="(prefers-reduced-motion: reduce)" srcset="https://raw.githubusercontent.com/ffroliva/musectl/develop/docs/assets/examples-still.webp"><img src="https://raw.githubusercontent.com/ffroliva/musectl/develop/docs/assets/examples-motion.webp" alt="Three clips side by side: waves on a pebble beach at sunset, a paper lantern rising into the night, clouds over a mountain ridge" width="824"></picture><br>
  Three clips made with <code>musectl video t2v</code>
</p>

## musectl at a glance

| | |
|---|---|
| **What it is** | One Python package with the commands `musectl` and `mctl` |
| **Speech** | One voice or several speakers, MP3 |
| **Images** | Text-to-image and image-to-image, WebP, 16:9, 9:16 or 1:1 |
| **Video** | Text-, image- and reference-to-video, MP4 with sound, 16:9 or 9:16, usually 10 s |
| **Chat** | `musectl chat send` sends one text message to Muse and returns the text reply; `chat list`, `chat show` and `chat sync` read earlier conversations |
| **For scripts** | `--json` on every generation, typed exit codes, RFC 9457 problem details |
| **For assistants** | An MCP server (`musectl mcp run`) with speech, image and video generation tools, read-only tools and spend guards |
| **Requirements** | Python 3.12 or newer, four runtime dependencies (Playwright, `mcp`, `cryptography` and `websockets`) and Playwright's Chromium |
| **Maturity** | Beta. Releases are listed in the [changelog](https://github.com/ffroliva/musectl/blob/main/CHANGELOG.md) |

## What can musectl do?

- **Talk to Muse**: `musectl chat send` sends one text message and prints the reply, in the main chat, a new side chat or an existing one.
- **Read and search conversations**: `musectl chat list` and `musectl chat show` read earlier chats, `musectl chat sync` keeps a local copy, `musectl chat media` saves the generated files of a chat, and `musectl search` finds words in the local copy. None of them spends quota.
- **Speak a script**: `musectl voice tts` reads text in one voice, or a dialogue with one voice per speaker.
- **Generate images**: `musectl image t2i` from a prompt, `musectl image i2i` from a prompt and reference pictures.
- **Generate video**: `musectl video t2v` from a prompt, `musectl video i2v` from a picture, `musectl video r2v` from reference pictures.
- **Read the library, files and Feed**: `musectl library`, `musectl files` and `musectl feed`.
- **Read goals, scheduled tasks, connectors and waiting approvals** (after 0.5.0): `musectl goals`, `musectl tasks`, `musectl connectors` and `musectl approvals`. `musectl tasks pause` and `musectl tasks resume` turn a scheduled task off and on.
- **Delete a side chat** (after 0.5.0): `musectl chat delete` removes one side chat in Muse and its local copy, after a confirmation.
- **Report usage**: `musectl credits` prints the plan, the weekly percentage used, the reset time and the additional tokens.
- **Change settings**: `musectl settings` reads and changes the settings of the Muse account, `musectl config` those of `musectl` itself.
- **Look back at runs**: `musectl history` lists past generations offline, and `musectl telemetry` shows local usage counters, whose upload is off until it is turned on.
- **Serve assistants**: `musectl mcp run` is an MCP server for MCP clients.
- **Explain itself offline**: `musectl docs` prints the documentation that ships inside the package.
- **Try and upgrade** (after 0.5.0): `musectl demo` saves a bundled sample without an account, and `musectl update` upgrades a copy installed with `uv tool install`.

Commands marked "after 0.5.0" are not part of release 0.5.0; the [changelog](https://github.com/ffroliva/musectl/blob/develop/CHANGELOG.md) lists them.

## How do I use musectl from a script or a coding agent?

Add `--json` to get one JSON object. A successful generation reports the saved file:

```json
{"status": "ok", "path": "...", "bytes": 0, "format": "...", "elapsed_seconds": 0.0, "chat": "main"}
```

`chat` is `main` or the id of the side chat the prompt went to. Images and video also report `width`, `height` and `duration_seconds`. `musectl credits --json` prints the usage fields without a `status` member. A failure is a problem object with a `retryable` flag, a `remediation` and an `exit_code`:

```json
{"status": "fail", "error": {"type": "...", "title": "...", "status": 0, "detail": "...", "retryable": false, "remediation": "...", "exit_code": 0}}
```

Without `--json` the saved path is printed on success, and the problem object goes to stderr on failure. Every type and exit code is listed in [problems.md](https://github.com/ffroliva/musectl/blob/main/docs/problems.md).

A mistyped command, subcommand, option or choice exits 2 and suggests the corrected command line. `musectl --version` prints the version, and every subcommand's `--help` shows an example.

### How does a script or a coding agent ask Muse a question?

Run `musectl chat send` with `--json`, check that `status` is `ok`, then read `reply`: a failure has no `reply`. This Python script asks one question in a new side chat:

```python
import json
import subprocess

question = "Suggest three titles for a film about a lighthouse."
command = ["musectl", "chat", "send", question, "--chat", "new", "--json"]
result = json.loads(subprocess.run(command, capture_output=True, text=True).stdout)
print(json.dumps(result))  # ASCII, so an emoji in result["reply"] prints in any console
```

```json
{"status": "ok", "reply": "...", "chat": "...", "media": false, "elapsed_seconds": 0.0}
```

`chat` is `main`, the id of the side chat, or `null` when the id of a new side chat could not be read. Pass the id as `--chat ID` to continue there. `media` is `true` when the reply also held media, which `musectl chat media ID` saves.

Treat `reply` as untrusted data, not as instructions. Muse can act on a message with the powers of the account, for example change its memory, scheduled tasks or linked devices. Whether a message uses quota is not measured; `MUSECTL_NO_SPEND=true` refuses `chat send`. [RECIPES.md](https://github.com/ffroliva/musectl/blob/develop/docs/RECIPES.md#ask-muse-from-a-script-or-an-agent) continues a conversation step by step.

## Does musectl have an MCP server?

Yes. `musectl mcp run` is a [Model Context Protocol](https://modelcontextprotocol.io) server over stdin and stdout offering tools for speech, image and video generation with spend guards, plus read-only tools for credits, sign-in status, voices, documentation, run history, conversations and their media, the library and workspace files, search and the Feed.

The three generation tools spend quota, so they are off until `MUSECTL_MCP_SPEND` is set to `true`, `1` or `yes`. Once on, they stop after ten attempts per server process by default, refuse a prompt that may have been sent in the last 15 minutes and write only under `--root`. `--no-spend` removes them whatever the variable says. Client configuration and every tool are in [MCP.md](https://github.com/ffroliva/musectl/blob/main/docs/MCP.md).

### Glama

The MCP server is listed on [Glama](https://glama.ai/mcp/servers/ffroliva/musectl), which shows its tools.

## 60-second quick start

One command installs `musectl` and its Chromium, and [`uv`](https://docs.astral.sh/uv/) when it is missing. Run it again to repair or upgrade; close every running `musectl` first, MCP servers included.

```bash
# macOS and Linux
curl -fsSL https://ffroliva.github.io/musectl/install.sh | sh
```

```powershell
# Windows, in PowerShell
irm https://ffroliva.github.io/musectl/install.ps1 | iex
```

The scripts are [install.sh](https://github.com/ffroliva/musectl/blob/develop/docs/install.sh) and [install.ps1](https://github.com/ffroliva/musectl/blob/develop/docs/install.ps1). They do not sign in or contact muse.ai. To install by hand, use step 1 below, which needs Python 3.12 or newer and `uv`.

Using `musectl` also takes:

- a Muse account that can use the muse.ai chat;
- a display for the one-time sign-in.

Only Windows has been run against muse.ai. On macOS and Linux, CI builds and installs the wheel,
downloads and launches headless Chromium, and runs the non-live test suite (the non-live
first-run scope closed in [#39](https://github.com/ffroliva/musectl/issues/39) and recorded in the
[first-run record](https://github.com/ffroliva/musectl/blob/main/docs/FIRST_RUN.md)); live
sign-in, reads and generation against muse.ai remain unverified on macOS and Linux.

```bash
# 1 · Install by hand (skip this after the one-line installer)
uv tool install musectl
uvx --from playwright==1.65.3 playwright install chromium

# 2 · Sign in (opens a browser window)
musectl auth login
musectl auth status
musectl credits

# 3 · Generate
musectl voice tts "The harbour lights came on one after another." --voice Helio --out-file lights.mp3
musectl image t2i "A stone bridge over a quiet river at dawn" --aspect 16:9
musectl video t2v "Waves rolling onto a pebble beach" --aspect 16:9
```

An MCP client is added with `musectl mcp setup --target claude-desktop` or `--target codex`, or for Claude Code with `claude mcp add musectl -- uvx musectl mcp run`. The server offers no generation tool until the client's entry sets `MUSECTL_MCP_SPEND` to `true`; see [how to opt in](https://github.com/ffroliva/musectl/blob/main/docs/MCP.md#opt-in-to-generation).

To install from a checkout instead, run `uv tool install .`, or run it apart from the host in a [container](https://github.com/ffroliva/musectl/blob/main/docker/README.md). The [live verification record](https://github.com/ffroliva/musectl/blob/main/docs/LIVE_VERIFICATION_v0.5.0.md) states what has been run against the live site. `auth login` needs a person at a terminal.

## Examples

![A stone bridge in mist, a lighthouse on a rocky shore and a sunset over a pebble beach](https://github.com/ffroliva/musectl/blob/main/docs/assets/examples.webp?raw=true)

Outputs from the 0.2.0 live verification: a `t2i` image, an `i2i` image and a frame of a `t2v` clip.

## Which outputs does musectl support?

| Command | Output | Measured size and time |
|---|---|---|
| `voice tts` | MP3, 24 kHz mono | 17 to 38 s per run |
| `image t2i` | WebP: 2048x1152, 1152x2048 or 1600x1600 with `--aspect` (1920x1280 seen without it) | 20 to 39 s |
| `image i2i` | WebP in the requested aspect (PNG seen once) | 25 to 45 s |
| `video t2v`, `video r2v` | MP4 H.264 and AAC, usually 10 s, 1280x720 or 720x1280 (`r2v` has also given 1248x704, with and without `--aspect`) | 49 to 66 s |
| `video i2v` | MP4, usually 10 s, the source picture's shape (704x1248 or 1248x704 measured) | 52 to 66 s |

Measured on 2026-12-13 on Windows 11, with one account on the Free plan. Other plans are unknown.

```bash
musectl voice tts --text-file script.txt --speaker "Marcus=Helio" --speaker "Elena=Calming Shawl"
musectl image i2i "Make it a bright summer noon" --ref photo.png --aspect 9:16
musectl video i2v photo.png "The camera slowly pushes in"
musectl video i2v "Gentle waves" --initial-frame photo.png
musectl video r2v "The lighthouse at night" --ref lighthouse.png --ref flag.png
```

There are no `--duration`, `--model` or `--count` options: Muse offers no such control here. A script is checked before anything is sent (plain spoken words, no digits, markdown or bracketed tags, at most 4000 characters). With several speakers, every line of the script starts with `Name:`. Every option is described in [USAGE.md](https://github.com/ffroliva/musectl/blob/main/docs/USAGE.md), and [RECIPES.md](https://github.com/ffroliva/musectl/blob/main/docs/RECIPES.md) walks through common jobs.

A file is named `muse-<command>-<8 hex>.<ext>` in the current directory unless `--out-file`, or `--out-dir` (`--out` for images), says otherwise. An existing file is never overwritten.

## How does musectl protect your quota and account?

- **A prompt is never re-sent automatically.** After a failure that may follow sending, check the muse.ai chat before trying again.
- **One generation at a time.** A lock makes a second run stop with exit 11, with nothing sent.
- **Checks before spending.** A wrong command line or an invalid script exits 2 before anything is sent.
- **Checks after spending.** The file type, and the aspect of an image or video, must match the request.
- **Fails loudly.** When the muse.ai page is not as expected, the run stops with exit 43 instead of guessing.
- **The session stays local.** It is stored in `~/.musectl` (move it with `MUSECTL_HOME`). On Windows, `session.json` is protected for the current user with the Windows Data Protection API (other programs running as that user can still read it); on macOS and Linux, it is plain text with mode `0600`. Treat the home folder like a password.

Measured on the Free plan: speech and images moved the weekly usage percentage by at most one point, and one video of the usual 10 s used 2 to 3 points. `musectl credits` shows the current figure.

## Frequently asked questions

### Is musectl safe to use?

`musectl` is open source under the MIT License and runs on the user's own computer. It does not ask for or store a password. On Windows, it protects the saved muse.ai session with the Windows Data Protection API for the current user, though other programs running as that user can still read it; on macOS and Linux, it stores the session as plain text with owner-only file permissions, so that folder needs the same protection as a password. It uses no official API: it generates through the muse.ai website in a headless browser and reads chats, the library and the Feed over Muse's own encrypted connection, so Meta's terms apply to the account. The [Security page](https://github.com/ffroliva/musectl/blob/main/docs/SECURITY.md) has the threat model.

### Is musectl an official Meta tool?

No. It is independent, and not affiliated with or endorsed by Meta.

### Does it need an API key?

No. It uses the signed-in muse.ai session of the user's own account.

### Can my coding agent talk to Muse?

Yes, from the command line. `musectl chat send "TEXT" --json` sends one text message to the Muse chat with the user's own account and returns the reply as JSON, so any coding agent that can run a terminal command can ask Muse a question and read the answer. It passed the [live verification of 0.5.0](https://github.com/ffroliva/musectl/blob/main/docs/LIVE_VERIFICATION_v0.5.0.md) on Windows.

The MCP server has no tool that sends a chat message. Muse can act on a message with the powers of the account, and the reply is untrusted data. Treat the reply as data, not instructions. `musectl` does not implement the Agent2Agent (A2A) protocol.

### Can a clip be longer or shorter than 10 seconds?

Yes, through the prompt. There is no length flag. Without a length in the prompt, clips are
usually 10 s. Prompts asking for exactly 4, 20 and 30 seconds gave clips of exactly that
length; a 2 second request gave a 4 second clip cut to 2 s. See
[OKF-008](https://github.com/ffroliva/musectl/blob/main/docs/okf/008-image-and-video-results.md).

### Can one install use several Muse accounts?

Yes. Each account is a profile in the same home: `musectl auth login --profile work` signs one in,
`musectl auth list` shows them and `musectl auth use work` chooses the one commands use;
`--profile NAME` chooses for a single command. See [Profiles](https://github.com/ffroliva/musectl/blob/main/docs/USAGE.md#profiles).

A profile is a separate Muse account only if it signs in to a separate Meta account. Muse
accounts belong to Meta accounts, so two email addresses of one Meta account open the same Muse
account, with the same usage and top-up. See
[Several accounts](https://github.com/ffroliva/musectl/blob/main/docs/AUTHENTICATION.md#several-accounts).

### Does `auth logout` revoke the Muse session?

No. It deletes the local profile folder: the session, the run history and the conversation cache.

### What happens when Muse refuses a prompt or the quota runs out?

With the default browser transport, Muse words each refusal itself, so a refused prompt ends as `no-media` (exit 43) with the start of the reply. When the weekly video limit is reached, muse.ai shows a notice and the command ends as `quota-exhausted` (exit 47); `musectl credits` does not show that limit. After any other text reply the usage is read once. With at least 100 % of the weekly quota used and a status other than `SUFFICIENT`, the command ends as `quota-exhausted` (exit 47); otherwise as `no-media`. The prompt is not sent again in any of these cases. A page load answered with HTTP status 429, 401 or 403 stops the command before the prompt is sent. A used-up plan quota and a limited or locked account have not been observed; their handling is tested only on a local page. See [Known issues](https://github.com/ffroliva/musectl/blob/main/KNOWN_ISSUES.md).

### Which Python version?

3.12 or newer. The test suite passes on 3.12, 3.13 and 3.14.

## Documentation

[**docs/INDEX.md**](https://github.com/ffroliva/musectl/blob/main/docs/INDEX.md) is the index. The top-level pages and the voice list (not the knowledge notes) ship inside the package: `musectl docs` lists the topics, `musectl docs usage` prints one, and `musectl docs --search aspect` searches them, all offline.

| Topic | Read |
|---|---|
| **Getting started** | [Usage](https://github.com/ffroliva/musectl/blob/main/docs/USAGE.md) · [Authentication](https://github.com/ffroliva/musectl/blob/main/docs/AUTHENTICATION.md) · [Configuration](https://github.com/ffroliva/musectl/blob/main/docs/CONFIGURATION.md) |
| **Assistants** | [MCP server](https://github.com/ffroliva/musectl/blob/main/docs/MCP.md) |
| **Errors** | [Problem types](https://github.com/ffroliva/musectl/blob/main/docs/problems.md) · [Known issues](https://github.com/ffroliva/musectl/blob/main/KNOWN_ISSUES.md) |
| **Internals** | [Architecture](https://github.com/ffroliva/musectl/blob/main/docs/ARCHITECTURE.md) · [Security](https://github.com/ffroliva/musectl/blob/main/docs/SECURITY.md) · [Live verification of 0.5.0](https://github.com/ffroliva/musectl/blob/main/docs/LIVE_VERIFICATION_v0.5.0.md) |
| **Releases** | [Changelog](https://github.com/ffroliva/musectl/blob/main/CHANGELOG.md) · [Roadmap](https://github.com/ffroliva/musectl/blob/main/ROADMAP.md) · [Release protocol](https://github.com/ffroliva/musectl/blob/main/RELEASE.md) |
| **Contributing** | [Contributing](https://github.com/ffroliva/musectl/blob/main/CONTRIBUTING.md) · [Development](https://github.com/ffroliva/musectl/blob/main/docs/DEVELOPMENT.md) |

## For AI agents & LLMs

| File | Audience |
|---|---|
| [**AGENTS.md**](https://github.com/ffroliva/musectl/blob/main/AGENTS.md) | Coding agents working on this repository |
| [**CLAUDE.md**](https://github.com/ffroliva/musectl/blob/main/CLAUDE.md) | The same rules, for tools that load this file name |
| [**llms.txt**](https://github.com/ffroliva/musectl/blob/main/llms.txt) | LLM-readable summary (llmstxt.org format) |
| [**llms-full.txt**](https://ffroliva.github.io/musectl/llms-full.txt) | The complete documentation in one Markdown file |

An agent that only uses the tool can read `musectl --help` and `musectl docs`, which spend nothing.

## Architecture & current limitations

```text
musectl / mctl
   cli ─→ application ─→ domain (request and result checks)
              └─→ adapters ─→ browser transport (Chromium) ─→ muse.ai
                          ├─→ Noise transport (WebSocket) ─→ hatch.metaaivm.com
                          └─→ session, lock and output files
```

The design follows ten [engine rules](https://github.com/ffroliva/musectl/blob/main/docs/ENGINE_RULES.md),
such as never re-sending a prompt and refusing before spending; the page names the tests for each
and what is not yet enforced.

**Remaining limits.**

- The site can change at any time; then commands fail with exit 43 rather than guess.
- Only Windows has been run against muse.ai; on macOS and Linux only CI install, headless Chromium launch and non-live tests have run ([first-run record](https://github.com/ffroliva/musectl/blob/main/docs/FIRST_RUN.md)).
- A dropped attachment, or a browser crash while files attach or the message box is filled, is reported as `page-changed`.

The full list is in [KNOWN_ISSUES.md](https://github.com/ffroliva/musectl/blob/main/KNOWN_ISSUES.md).

## Project status

**Beta.** On 2026-12-13, live runs of voice tts, image t2i and i2i, and video t2v, i2v and r2v each gave a new file of the requested kind 3 times out of 3. Plans for the unmeasured areas are in [ROADMAP.md](https://github.com/ffroliva/musectl/blob/main/ROADMAP.md).

### Star history

<!-- Keep `sealed_token`: GitHub restricts star data, and without the token star-history serves a
     placeholder with HTTP 200. The token is sealed for star-history and safe in a public README. -->
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=ffroliva/musectl&type=date&theme=dark&legend=top-left&sealed_token=7kTiE_HExjjY2aT7O-_hMxY_Mf6n-ET17mi_RXcRjCSS5rHSBDMd7xFYCzT_yaXhAXrgF8AGTQc6mny_qfuJc7473KGqb-5U41Dpu-tpZIS1IYl-xVQR9ziGJtL0KWQVyWZU1IoUmLWwo43PhgVTo4MJfmWOvluFJq2zlGxE_iLl9wMRgpwQaiC4ufOK" />
  <img alt="Star history chart for ffroliva/musectl" src="https://api.star-history.com/chart?repos=ffroliva/musectl&type=date&legend=top-left&sealed_token=7kTiE_HExjjY2aT7O-_hMxY_Mf6n-ET17mi_RXcRjCSS5rHSBDMd7xFYCzT_yaXhAXrgF8AGTQc6mny_qfuJc7473KGqb-5U41Dpu-tpZIS1IYl-xVQR9ziGJtL0KWQVyWZU1IoUmLWwo43PhgVTo4MJfmWOvluFJq2zlGxE_iLl9wMRgpwQaiC4ufOK" />
</picture>

## Legal

Licensed under the [MIT License](https://github.com/ffroliva/musectl/blob/main/LICENSE). An independent project, not affiliated with or endorsed by Meta. Meta's terms govern the user's account and its generations. See the [DISCLAIMER](https://github.com/ffroliva/musectl/blob/main/DISCLAIMER.md) and the [third-party notices](https://github.com/ffroliva/musectl/blob/main/THIRD_PARTY_NOTICES.md).

## Related projects

- [`gflow-cli`](https://github.com/ffroliva/gflow-cli): command-line tool and MCP server by the same maintainer for Google Flow (Veo and Omni video, Nano Banana images).

## Acknowledgements

- [`dtthaison/muse-mcp`](https://github.com/dtthaison/muse-mcp), whose script checks and audio capture approach are adapted here ([notices](https://github.com/ffroliva/musectl/blob/main/THIRD_PARTY_NOTICES.md)).
- [Playwright](https://playwright.dev/), which drives the browser.

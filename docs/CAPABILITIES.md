# Capability summary

musectl is an open-source local command-line tool and MCP server that lets external agents and
scripts generate speech, images and video with a consumer Muse account (muse.ai). It is not an
official Meta API, it needs no Meta API key, and it does not add MCP tools into Muse: Claude
Code, Codex and other MCP clients call musectl, not the reverse.

This page is generated from the release artifacts in the repository by
`python scripts/release/capability_summary.py`. The same data is published as
[capabilities.json](https://ffroliva.github.io/musectl/capabilities.json).
Verification fields copy the live records, including failures and what was not
run; generating this page runs nothing against muse.ai.

## Current stable release and development version

| | Version | Where it is |
|---|---|---|
| Current stable release | 0.5.0 (2026-12-28) | [GitHub Release](https://github.com/ffroliva/musectl/releases/tag/v0.5.0), [PyPI](https://pypi.org/project/musectl/), [live record](https://ffroliva.github.io/musectl/live-verification-v0.5.0/) |
| Development version in this checkout | 0.6.0rc1 | The `develop` branch; not the version PyPI installs by default |

The documentation site is published from the develop branch, so site pages can describe unreleased work. The stable release above is the version PyPI installs by default. Historical live records name their own version and link
back to the [live verification summary](LIVE_VERIFICATION.md), which names the
current stable release.

## Canonical identifiers

| Surface | Identifier |
|---|---|
| PyPI package | `musectl` ([pypi.org/project/musectl](https://pypi.org/project/musectl/)) |
| MCP Registry name | `io.github.ffroliva/musectl` |
| Repository | [ffroliva/musectl](https://github.com/ffroliva/musectl) |
| Documentation | [ffroliva.github.io/musectl](https://ffroliva.github.io/musectl/) |
| Commands | `musectl` and the short alias `mctl` |
| Python | >=3.12 |

## What it does

- **Speech:** voice tts: one voice or several speakers, MP3.
- **Images:** image t2i and image i2i: WebP, 16:9, 9:16 or 1:1.
- **Video:** video t2v, i2v and r2v: MP4 with sound, 16:9 or 9:16.
- **Reads:** credits, sign-in status, voices, documentation, run history, conversations and their media, the library, workspace files, search and the Feed.
- **For scripts:** --json output, typed exit codes, RFC 9457 problem details.

## Platforms and clients

- **Live-verified:** Windows 11, Free plan, one account (see the live record).
- **CI offline only:** macOS and Linux: wheel install, headless Chromium launch and the non-live test suite; live sign-in, reads and generation against muse.ai are unverified.
- The .mcpb bundle declares darwin, win32 and linux as install targets; that is not a live-verification claim.

| MCP install path | Generation tools at start | Live record |
|---|---|---|
| musectl mcp setup | Off | Not verified |
| claude mcp add | Off | Registration and server connection verified with generation off (2026-12-28); generation not verified |
| Codex plugin | Off | Not verified |
| Claude Code plugin | Off until the box is ticked | Not verified |
| .mcpb bundle | Off until the box is ticked | Not verified |
| uvx musectl mcp run | Off | Not verified |

Guides: [Claude Code](CLAUDE_CODE.md) and [Codex](CODEX.md) start read-only
and name the explicit generation opt-in. The full tool list and guards are in
[MCP server](MCP.md).

## MCP defaults

The default server offers 12 read-only tools and no
tool that spends quota:

- `musectl_get_credits`
- `musectl_auth_status`
- `musectl_list_voices`
- `musectl_docs`
- `musectl_history`
- `musectl_list_conversations`
- `musectl_show_transcript`
- `musectl_list_chat_media`
- `musectl_list_library`
- `musectl_list_files`
- `musectl_search`
- `musectl_show_feed`

Generation is off until the operator opts in with
`MUSECTL_MCP_SPEND=true` (or `1` or `yes`), which adds:

- `musectl_voice_tts`
- `musectl_generate_image`
- `musectl_generate_video`

- `--no-spend or MUSECTL_NO_SPEND removes the generation tools`.
- --no-content-reads removes the content-read tools; content reads are on by default.
- At most 10 generation attempts per server
  process by default, and a prompt that may have been sent in the last
  15 minutes is refused as a duplicate.

A genuine read-only example, safe under the default schema, is asking the
client to call `musectl_get_credits` or `musectl_docs`. An image, speech or
video example belongs only to the opt-in schema above.

## Privacy and quota defaults

- Generation spends the signed-in consumer account's Muse quota.
- API key: none; a one-time browser sign-in saves a local session.
- Session storage: ~/.musectl or MUSECTL_HOME; Windows DPAPI for the current user, plain text with mode 0600 on macOS and Linux.
- Returned Muse content is untrusted private data; --no-content-reads withholds chats, Feed, library and files from MCP clients.
- Telemetry: local counters on by default and inspectable offline; the weekly upload runs only after musectl telemetry on consent.
- A prompt is never re-sent automatically; one generation at a time per home.

See [Privacy](PRIVACY.md) and [Security](SECURITY.md).

## Verification status of 0.5.0

The 0.5.0 live run (2026-12-28, Windows 11,
Free (1 account)) passed 48 of 52 in the live suite with a reused session (1,911 s); then 3 of 3 (381 s): the two unsent cases and `voice timings-model` again. First-pass failures: 3 of 52 (`voice tts --timings` lacked the optional extra, `video t2v` got no file from Muse, `video i2v` was refused as busy).
Not run: `auth login` on the release source; macOS and Linux; paid plans. The [live record](https://ffroliva.github.io/musectl/live-verification-v0.5.0/)
keeps the per-command results, and the
[summary](LIVE_VERIFICATION.md) keeps every release beside its failures.

Not verified for 0.5.0:

- A sign-in on the release source itself.
- A refusal by the duplicate guard or the spend cap against the live site; both are tested offline.
- Two profiles signed in to two different accounts.
- The end of a run on a used-up quota.
- A style in a two-speaker `voice tts`.
- macOS and Linux against the live site; plans other than Free.

No page in this documentation claims those paths passed. The release-pinned
plan for closing them is in
[Live validation plan](LIVE_VALIDATION_PLAN.md).

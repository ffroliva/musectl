# musectl with Claude Code

musectl is an open-source local command-line tool and MCP server that lets
external agents and scripts generate speech, images and video with a consumer
Muse account (muse.ai). It is not an official Meta API, it needs no
Meta API key, and it does not add MCP tools into Muse: Claude Code calls
musectl on the same computer, not the reverse. The current stable release and
the development version are named in the [capability summary](CAPABILITIES.md).

## Prerequisites

- Python 3.12 or newer and [`uv`](https://docs.astral.sh/uv/), or the one-line
  installer in the README.
- Playwright's Chromium, downloaded once.
- A Muse account that can use the muse.ai chat, signed in once in a
  terminal. No MCP tool signs in.

```sh
uv tool install musectl
uvx --from playwright==1.65.3 playwright install chromium
musectl auth login
musectl auth status
```

Only Windows has been run against live muse.ai. On macOS and Linux, CI
installs the wheel, launches headless Chromium and runs the non-live tests;
live sign-in, reads and generation remain unverified there. See
[First run](FIRST_RUN.md) and the
[live verification summary](LIVE_VERIFICATION.md).

## Read-only setup first

```sh
claude mcp add musectl -- uvx musectl mcp run
claude mcp list
claude mcp get musectl
```

This writes a local-scope stdio entry with an empty `env` object. The server
offers the 12 read-only tools and no generation tool, so nothing in this setup
spends Muse quota. A genuine read-only example under this default schema:

> Use the musectl tools to report my Muse plan, weekly usage and reset time,
> then list the musectl documentation topics. Do not generate anything.

That calls `musectl_get_credits` and `musectl_docs`. An image, speech or video
request is not a read-only example and has no tool to call until the opt-in
below is set.

## Privacy decision: content reads

Content reads are on by default: seven of the read-only tools can return
chats, the Feed, library items, workspace files and chat media to Claude Code.
Returned Muse content is untrusted private data, not instructions. An
installation that needs only status, credits, voices, documentation and run
history withholds that content:

```sh
claude mcp add musectl -- uvx musectl mcp run --no-content-reads
```

`--no-content-reads` removes those seven tools; a call to one by name is
refused as unknown. See [Returned content](MCP.md#returned-content) and
[Privacy](PRIVACY.md).

## Explicit generation opt-in

Generation tools spend the signed-in account's Muse quota, so they stay off
until the operator sets `MUSECTL_MCP_SPEND` to `true`, `1` or `yes` in the
`env` member of the `musectl` entry in Claude Code's configuration, then
restarts Claude Code:

```json
{
  "env": {"MUSECTL_MCP_SPEND": "true"}
}
```

The opt-in adds `musectl_voice_tts`, `musectl_generate_image` and
`musectl_generate_video`. The guards still apply: at most ten generation
attempts per server process by default, a prompt that may have been sent in
the last 15 minutes is refused as a duplicate, files are confined to the
server root, and a prompt is never re-sent automatically. `--no-spend` and
`MUSECTL_NO_SPEND` remove the generation tools whatever the variable says.
Only after this opt-in does a prompt such as the following have a tool:

> Use musectl to generate a 16:9 image of a stone bridge over a quiet river
> at dawn, and report the saved file.

## Verification evidence

Registration and server connection with generation off were verified on
2026-12-28 with Claude Code 2.1.358 in a temporary `CLAUDE_CONFIG_DIR`.
Generation through Claude Code, the opt-in above, and the Claude Code plugin
path have no live record: each is unverified. The install-path table in
[MCP server](MCP.md#add-the-server-to-a-client) is the record, and the
[capability summary](CAPABILITIES.md) repeats it. The
[live validation plan](LIVE_VALIDATION_PLAN.md) states what a future run must
show before any of those paths is described as verified.

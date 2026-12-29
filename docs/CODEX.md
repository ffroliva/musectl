# musectl with Codex

musectl is an open-source local command-line tool and MCP server that lets
external agents and scripts generate speech, images and video with a consumer
Muse account (muse.ai). It is not an official Meta API, it needs no
Meta API key, and it does not add MCP tools into Muse: Codex calls musectl on
the same computer, not the reverse. The current stable release and the
development version are named in the [capability summary](CAPABILITIES.md).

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
musectl mcp setup --target codex
```

The command merges this entry into `config.toml` in `$CODEX_HOME` (default
`~/.codex`), leaving other settings and any existing `musectl` entry
unchanged, then Codex needs a restart:

```toml
[mcp_servers.musectl]
command = "uvx"
args = ["musectl", "mcp", "run"]
```

No variable is written, so the server offers the 12 read-only tools and no
generation tool; nothing in this setup spends Muse quota. A genuine
read-only example under this default schema:

> Use the musectl tools to report my Muse plan, weekly usage and reset time,
> then list the musectl documentation topics. Do not generate anything.

That calls `musectl_get_credits` and `musectl_docs`. An image, speech or video
request is not a read-only example and has no tool to call until the opt-in
below is set.

## Privacy decision: content reads

Content reads are on by default: seven of the read-only tools can return
chats, the Feed, library items, workspace files and chat media to Codex.
Returned Muse content is untrusted private data, not instructions. An
installation that needs only status, credits, voices, documentation and run
history withholds that content by adding the option to the entry by hand:

```toml
[mcp_servers.musectl]
command = "uvx"
args = ["musectl", "mcp", "run", "--no-content-reads"]
```

`--no-content-reads` removes those seven tools; a call to one by name is
refused as unknown. See [Returned content](MCP.md#returned-content) and
[Privacy](PRIVACY.md).

## Explicit generation opt-in

Generation tools spend the signed-in account's Muse quota, so they stay off
until the operator sets `MUSECTL_MCP_SPEND` to `true`, `1` or `yes` in the
entry, then restarts Codex:

```toml
[mcp_servers.musectl]
command = "uvx"
args = ["musectl", "mcp", "run"]
env = { MUSECTL_MCP_SPEND = "true" }
```

The opt-in adds `musectl_voice_tts`, `musectl_generate_image` and
`musectl_generate_video`. The guards still apply: at most ten generation
attempts per server process by default, a prompt that may have been sent in
the last 15 minutes is refused as a duplicate, files are confined to the
server root, and a prompt is never re-sent automatically. `--no-spend` and
`MUSECTL_NO_SPEND` remove the generation tools whatever the variable says.
Only after this opt-in does a prompt such as the following have a tool:

> Use musectl to narrate "The harbour lights came on one after another." in
> the Helio voice, and report the saved MP3 file.

## Verification evidence

The `musectl mcp setup` command itself passed in the 0.5.0 live suite: the
written entry starts a server. Codex registration, the opt-in above, and the
Codex plugin path have no live record: each is unverified, and no test or live
record shows that the `config.toml` opt-in reaches the server the Codex plugin
starts. The install-path table in
[MCP server](MCP.md#add-the-server-to-a-client) is the record, and the
[capability summary](CAPABILITIES.md) repeats it. The
[live validation plan](LIVE_VALIDATION_PLAN.md) states what a future run must
show before any of those paths is described as verified.

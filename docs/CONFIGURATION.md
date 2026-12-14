# Configuration

musectl reads defaults from a config file and from environment variables. A command-line flag wins
over an environment variable, an environment variable over the config file, and the config file over
the built-in default.

## Install

It needs Python 3.12 or later, [uv](https://docs.astral.sh/uv/) and a Muse account.

```sh
uv tool install musectl
uvx --from playwright==1.65.3 playwright install chromium
```

From a checkout, use `uv tool install .` instead of the first line. Both `musectl` and
`mctl` are installed.

Windows is the only platform measured. macOS and Linux are unverified.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `MUSECTL_HOME` | `~/.musectl` | Folder for the session, login profile and lock |
| `MUSECTL_CONFIG` | `<home>/config.json` | Config file to use instead of the one in the home folder, for example one per script |
| `MUSECTL_HISTORY` | `store` | Prompt retention: `store`, `redacted` (hash only) or `off`; an empty value counts as unset. Any other value makes generation commands refuse before anything is sent |
| `MUSECTL_TRANSPORT` | `auto` | How Muse is reached: `auto`, `noise` or `browser`; the `--transport` flag wins. Any other value exits 2 |
| `MUSECTL_MCP_SPEND` | unset | Read by `mcp run`: when set, only `true`, `1` or `yes` keeps the [MCP](MCP.md#start) generation tools |
| `MUSECTL_TELEMETRY` | unset | Set to `0`, `false`, `off` or `no` to disable local usage counters in `telemetry.db` |
| `DO_NOT_TRACK` | unset | Any non-empty value other than `0` disables local usage counters in `telemetry.db` |

## Config file

`musectl config` stores defaults for two settings in `config.json`, a JSON object written
atomically and readable by its owner only. A missing file means no settings; a file that is not a
JSON object, or that holds an unknown key or a value that is not allowed, makes the command exit 2
and names the file. `musectl config path` prints the file in effect.

| Key | Values | Default | Environment variable |
|---|---|---|---|
| `transport` | `auto`, `noise`, `browser` | `auto` | `MUSECTL_TRANSPORT` (flag `--transport`) |
| `history` | `store`, `redacted`, `off` | `store` | `MUSECTL_HISTORY` |

With `transport` set to `auto`, a command tries the Noise transport first and uses the browser only
when the Noise transport fails before anything is sent (`network` or `protocol-changed`). See
[Usage](USAGE.md#musectl-config) for the commands.

## Files

| File | Where | Written by |
|---|---|---|
| `session.json` | home folder | `auth login` |
| `musectl-profile-*/` | home folder, only while `auth login` runs | `auth login` |
| `login.lock` | home folder | `auth login`, `auth logout` |
| `generate.lock` | home folder | every generation |
| `config.json` | home folder, or the file `MUSECTL_CONFIG` names | `config set`, `config unset` |
| `history.db` | home folder | generations and `history clear` |
| `cache.db` | home folder | `chat list`, `chat show`, `chat sync`; removed content by `auth logout` |
| `telemetry.db` | home folder | local weekly usage counters (never uploaded) |
| `telemetry.off` | home folder | `telemetry off` (keeps local telemetry disabled) |
| `muse-<command>-<8 hex>.<ext>` | current directory, `--out-dir` or `--out` | generation commands |

See [Authentication](AUTHENTICATION.md#session-storage) for what the home folder holds.

## Output destination

| Command group | Folder flag | File flag | Extension |
|---|---|---|---|
| `voice tts` | `--out-dir` | `--out-file` | `.mp3` |
| `image t2i`, `image i2i` | `--out` | `--out-file` | `.webp` |
| `video t2v`, `video i2v`, `video r2v` | `--out-dir` | `--out-file` | `.mp4` |

The folder flag and `--out-file` cannot be combined.

## Browser

| Aspect | Value |
|---|---|
| Engine | Playwright's Chromium (`playwright==1.65.3`) |
| Generation, `credits`, `auth status` | headless |
| `auth login` | visible window |

Timeouts are fixed; see [Usage](USAGE.md#timeouts).

## Troubleshooting

| Symptom | Action |
|---|---|
| Exit 24, the browser could not be started | Run the `playwright install chromium` line above; close other browser windows opened by musectl |
| Exit 3 | Run `musectl auth login` |
| Exit 11 | Wait for the other generation, or for Muse to finish answering in the chat |
| Exit 44 | Look in the muse.ai chat before running the command again |

All types are in the [Error envelope reference](problems.md).

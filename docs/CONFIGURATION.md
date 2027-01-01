# Configuration

musectl reads settings from the environment and from `.env` files. A command-line flag wins over
an environment variable, an environment variable over `./.env` in the working directory,
`./.env` over `<home>/.env` ([with limits](#env-files)), and `<home>/.env` over the built-in default.

## Install

It needs Python 3.12 or later, [uv](https://docs.astral.sh/uv/) and a Muse account.

```sh
uv tool install musectl
uvx --from playwright==1.65.3 playwright install chromium
```

From a checkout, use `uv tool install .` instead of the first line. Both `musectl` and
`mctl` are installed.

Only Windows has been run against muse.ai. What has been run on macOS and Linux is in the
[first-run record](FIRST_RUN.md).

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `MUSECTL_HOME` | `~/.musectl` | Folder for the profiles, settings, voice catalog and telemetry |
| `MUSECTL_PROFILE` | unset | Profile commands use when `--profile` is not given; see [Profiles](USAGE.md#profiles) |
| `MUSECTL_MAX_GENERATIONS` | unset | Positive integer (at most 9 digits) cap on runs that may have been sent in the last 24 hours in this account, under every profile that holds it or whose account is not known, from the command line and the MCP tools together; unset means no cap. Refused when `MUSECTL_HISTORY=off`; any invalid value exits 2 |
| `MUSECTL_NO_SPEND` | unset | Set to `true`, `1` or `yes` (in any case) to refuse every generation, from the command line or an MCP tool, and `chat send` before anything is sent or a browser starts; `mcp run` then offers no generation tool; `false`, `0` or `no` disables it; any other value exits 2 |
| `MUSECTL_ENV_FILE` | `./.env` | `.env` file that takes the place of `./.env`; the `--env-file` flag wins. The file must exist |
| `MUSECTL_HISTORY` | `store` | Prompt retention: `store`, `redacted` (hash only) or `off`; an empty value counts as unset. Any other value makes generation commands refuse before anything is sent. [Generation over Noise](USAGE.md#generating-without-a-browser) refuses `off` |
| `MUSECTL_TRANSPORT` | `auto` | How Muse is reached: `auto`, `noise` or `browser`; the `--transport` flag wins. Any other value exits 2 |
| `MUSECTL_MCP_SPEND` | unset | Read by `mcp run`: only `true`, `1` or `yes` offers the [MCP](MCP.md#start) generation tools |
| `MUSECTL_TELEMETRY` | unset | Set to `0`, `false`, `off` or `no` to disable local usage counters in `telemetry.db` and the weekly upload |
| `DO_NOT_TRACK` | unset | Any non-empty value other than `0` disables local usage counters in `telemetry.db` and the weekly upload |
| `PYTHONIOENCODING` | unset | Python's own variable, `encoding:errors`. On Windows, an encoding named here replaces the UTF-8 of [output to a file or a pipe](USAGE.md#common-behaviour) |
| `PYTHONUTF8` | unset | Python's own variable. On Windows, any non-empty value leaves the encoding of output to a file or a pipe to Python |

## `.env` files

The keys are the environment variable names. `musectl config` reads and writes two files:
`<home>/.env` (the default target of `config set`) and `./.env` in the working directory (`--local`).
A script that needs its own settings runs from its own folder with a `./.env`, or names a file with
`--env-file PATH` or `MUSECTL_ENV_FILE`. The named file takes the place of `./.env` in the order
above, `--local` then targets it, and a named file that does not exist or cannot be read makes the
command exit 2 naming it: create an empty file to start one. The option works before or after the
command.

| Key | Values | Default | Set by `config set` |
|---|---|---|---|
| `MUSECTL_TRANSPORT` | `auto`, `noise`, `browser` | `auto` | yes (flag `--transport` wins) |
| `MUSECTL_HISTORY` | `store`, `redacted`, `off` | `store` | yes |
| `MUSECTL_HOME` | a folder | `~/.musectl` | only with `--local` and a named env file |
| `MUSECTL_PROFILE` | a profile name | unset | yes (flag `--profile` wins; `musectl auth use` sets it) |
| `MUSECTL_MAX_GENERATIONS` | positive integer (at most 9 digits) | unset | yes |
| `MUSECTL_NO_SPEND` | `true`, `false`, `1`, `0`, `yes`, `no` (any case) | unset | yes |
| `MUSECTL_TELEMETRY` | `on`, `off` | `on` | no: use `musectl telemetry on` or `off` |
| `MUSECTL_MCP_SPEND` | environment only | unset | no |

With `MUSECTL_TRANSPORT` at `auto`, `voice tts`, `image t2i` and `video t2v` use the browser. `noise` in this
variable has the effect of `--transport noise`: they open no browser, refuse `--cost` and need a readable history
(`store` or `redacted`). `auth status` tries the
Noise transport first and uses the browser only when the Noise transport fails before anything is sent (`network` or `protocol-changed`).

The working folder can belong to someone else, such as a repository just cloned, so `./.env` has three limits. A
file named with `--env-file` or `MUSECTL_ENV_FILE` has none of them.

- It cannot set `MUSECTL_HOME`. While it holds that line and the environment does not set the variable, every
  command except `config` and `docs` exits 2 and says how to go on.
- For `MUSECTL_NO_SPEND`, `MUSECTL_MAX_GENERATIONS` and `MUSECTL_HISTORY` it can only tighten what `<home>/.env`
  sets: the stricter value applies. `off` is stricter than `redacted`, and `redacted` than `store`.
- It cannot replace a `MUSECTL_PROFILE` that `<home>/.env` sets, for example with `musectl auth use`. While
  `<home>/.env` names no profile, `./.env` can choose one.

`config list` says when it ignores a value in `./.env`. A relative `MUSECTL_ENV_FILE` such as `.env` makes the file of
every folder a named one, so use an absolute path.

The home is resolved from the environment variable, else from `MUSECTL_HOME` in a named env file, else from
the default; a `MUSECTL_HOME` line in `<home>/.env` has no effect, and `config list` says so. A line
in a file reads `KEY=value`; `#` starts a comment, single or double quotes keep spaces, and no
`${NAME}` expansion happens. `config set` keeps every other line and comment, replaces the file
atomically, makes it readable by its owner only and never writes through a symbolic link.

A value that is not allowed makes every command except `config` and `docs` exit 2 with a problem
that names the key, the source and the repair command. `config` keeps running so that the value can
be fixed with `musectl config set KEY VALUE` or `musectl config unset KEY` (add `--local` for
`./.env`). An empty value counts as unset. See [Usage](USAGE.md#musectl-config) for the commands.

## Files

| File | Where | Written by |
|---|---|---|
| `session.json` | profile folder | `auth login` |
| `musectl-profile-*/` | profile folder, only while `auth login` runs | `auth login` |
| `login.lock` | profile folder | `auth login`, `auth logout` |
| `generate.lock` | profile folder | every generation, `auth logout` |
| `account` | profile folder | `auth login` |
| `locks/<account>.lock` | home folder | every generation, `auth logout` |
| `.env` | home folder, and the working directory with `--local` | `config set`, `config unset` |
| `history.db` | profile folder | generations and `history clear` |
| `cache.db` | profile folder | `chat list`, `chat show`, `chat sync`, read by `search`; removed content by `auth logout` |
| `voices.json` | home folder | `voice list` |
| `custom-voices.json` | home folder | `voice custom create`, `voice custom delete` |
| `telemetry.db` | home folder | local weekly usage counters, sent weekly only after `telemetry on` ([Privacy](PRIVACY.md#weekly-upload)) |
| `telemetry.consent` | home folder | `telemetry on` (consent to the weekly upload) |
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
| Generation, `credits`, `settings show`, `settings set`, `auth status` | headless |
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

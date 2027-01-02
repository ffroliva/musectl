# Privacy

This page states what `musectl` stores on the local machine, what it sends over the network,
how to control or clear stored data, and what the documentation website loads and stores in the
browser. Every statement comes from the code, the test suite, the built website or, where it is
attributed to Cloudflare, from Cloudflare's published pages; anything not covered by those
sources is stated as unknown.

## What musectl stores on the machine

`musectl` has no configuration file. It stores runtime state in one home folder, `~/.musectl`
by default or the path set in `MUSECTL_HOME`, and writes generated media to the destination
chosen for each command.

| Path | Location | Purpose | Written by |
|---|---|---|---|
| `profile_<name>/` | home folder | One folder per profile; two profiles may hold one Muse account. It holds that profile's `session.json`, sign-in profile, `history.db`, `cache.db`, `account`, `generate.lock` and `login.lock`; the rows below marked "profile folder" are in it | `musectl auth login`, and any command on a home made before profiles |
| `session.json` | profile folder | Playwright browser storage state limited to `muse.ai` (cookies whose domain is `muse.ai` or a subdomain of it, and the origin storage of origins on those hosts); protected with the Windows Data Protection API for the current user on Windows (other programs running as that user can still read it) and stored as plain text on macOS and Linux | `musectl auth login` |
| `account` | profile folder | 16 hexadecimal characters: a truncated SHA-256 of the id of the account's main chat, used to tell profiles of one account apart; no chat id, name or address | `musectl auth login` |
| `locks/<account>.lock` | home folder | OS handle lock that allows one generation at a time per Muse account, named after `account` | Generation commands, `musectl chat send`, `musectl chat delete`, `musectl auth logout` |
| `musectl-profile-*/` | profile folder | Temporary Chromium browser profile used for interactive sign-in; deleted when the sign-in browser closes | `musectl auth login` |
| `.env` | home folder; also the working directory with `--local` | Settings written by the user (`MUSECTL_TRANSPORT`, `MUSECTL_HISTORY`, `MUSECTL_PROFILE`, and `MUSECTL_HOME` in a file named with `--env-file`); no credentials | `musectl config set`, `musectl config unset` |
| `history.db` | profile folder | SQLite database of generation runs, including prompt text by default | Generation commands, `musectl history list` (when not `off`), `musectl history clear --yes` |
| `cache.db` | profile folder | SQLite database of conversations, messages and Feed items read with `musectl`; message text is kept when `MUSECTL_HISTORY` is `store` and dropped when it is `redacted`; Feed titles, text and media names are kept when `MUSECTL_HISTORY` is `store` and omitted when it is `redacted`; nothing is written when it is `off`, except the id of the main chat by `musectl chat delete`. It also holds a word index of the cached message text for `musectl search`, which a purge, `musectl auth logout` and a `redacted` rewrite clear with the text. While another `musectl` process reads the cache, cleared text can remain in the cache log (`cache.db-wal`) until that process ends. | `musectl chat list`, `show`, `sync`, `media` and `musectl feed`; deleted by `musectl auth logout` |
| `telemetry.db` | home folder | SQLite database of weekly local usage and failure counters, and the state of the weekly upload (notice shown, reports sent, last attempt) | CLI commands (except `--help`, `--version`, `musectl docs` and `musectl telemetry`) and MCP tool calls when enabled; `musectl telemetry on` |
| `telemetry.consent` | home folder | Time and notice version of the consent to the weekly upload | `musectl telemetry on`; deleted by `musectl telemetry off` |
| `telemetry.off` | home folder | Empty opt-out sentinel file that keeps local telemetry disabled even if `telemetry.db` is deleted | `musectl telemetry off` |
| `voices.json` | home folder | Muse's voice catalog (ids, names, genders, accents, tones, descriptions) and the time it was read; no account data | `musectl voice list` |
| `custom-voices.json` | home folder | The voices the user named: name, Muse voice, speed and style text; no account data | `musectl voice custom create`, `musectl voice custom delete` |
| `generate.lock` | profile folder | OS handle lock that allows one generation at a time per profile | Generation commands, `musectl chat send`, `musectl chat delete`, `musectl auth logout` |
| `login.lock` | profile folder | OS handle lock that allows one sign-in at a time; holds no account data | `musectl auth login`, `musectl auth logout` |
| `muse-<subcommand>-<8 hex>.<ext>` or a safe title-based name | current directory or chosen output path | Generated media or downloaded library/workspace files | Generation, `musectl library get` and `musectl files get` |

`musectl mcp setup` writes outside the home folder: it adds an entry to the configuration file of
the chosen MCP client and, when that file already existed, first keeps a copy of it beside it,
named `<file>.musectl-backup`. The copy holds everything the file held, including any secrets in
other entries, and stays until it is deleted by hand. A run killed mid-write can leave a
`*.musectl-tmp` file in the same folder. The file is located through `LOCALAPPDATA` or `APPDATA` on Windows,
`XDG_CONFIG_HOME` on Linux and `CODEX_HOME` for Codex. `musectl mcp run` reads
`MUSECTL_MCP_SPEND`, which only decides whether the generation tools are offered.

Output destination options are mutually exclusive per command:

- `musectl voice tts`, `musectl video t2v`, `musectl video i2v`, `musectl video r2v` and
  `musectl demo` accept `--out-dir` (directory) or `--out-file` (exact file path).
- `musectl image t2i` and `musectl image i2i` accept `--out-dir` (or its alias `--out`) or
  `--out-file`.
- `musectl library get` and `musectl files get` accept `-o`/`--out` (default `musectl-output`).
- Without an output option, generated files are written in the current directory.

Additional temporary or side files can appear during a run, and some can persist if a run is
interrupted or killed:

- A `musectl-profile-*/` folder (holding the cookies of every site used during sign-in) can persist if
  `musectl auth login` is killed before it deletes it, or if sign-in fails while the browser
  still holds a file of it, until the next `musectl auth login`, `musectl auth logout` or manual
  deletion removes it. A `profile/` folder written by an earlier release is deleted the same
  way when it holds Chromium's `Default/` folder, as is such a `profile-` folder of the 0.2.0 release candidate (see [What `auth logout` removes](#what-auth-logout-removes)). Only folders are removed.
- `session-*.tmp` in the profile folder while `session.json` is written atomically before
  replacing `session.json`. If a save is killed mid-write, a `session-*.tmp` file (holding
  session cookies, protected with the Windows Data Protection API on Windows and plain text on
  macOS and Linux) can persist until `musectl auth logout` or manual deletion removes it.
- `history.db-journal` created by SQLite as its rollback journal alongside `history.db` during
  transactions; a journal file can persist after an interrupted run. WAL mode is not set, so
  `history.db-wal` and `history.db-shm` files are not expected.
- `telemetry.db-wal` and `telemetry.db-shm` created by SQLite in WAL mode alongside
  `telemetry.db`; removed together with `telemetry.db` by `musectl telemetry off --delete`.
- A temporary `.probe` file (or the requested `--out-file` path) created and deleted in the
  output folder before generation starts to verify write access.
- Temporary browser data created by Playwright and Chromium during headless runs: `musectl`
  does not configure a user-data directory for headless launches, so where Playwright places
  temporary browser data (or whether any remains after an abrupt exit) is unknown to `musectl`.

Playwright's Chromium binary is downloaded separately into Playwright's own browser cache (see
[Configuration](CONFIGURATION.md#install)); `musectl` does not manage that cache.

### What run history records

When `MUSECTL_HISTORY` is `store` (the default), `history.db` stores one row per generation
run in the `runs` table (`musectl chat send` is not recorded in `history.db`, which holds
generation runs only):

- Run identity and timing: `id`, `started_at`, `finished_at`, `status` (`running`, `ok`,
  `fail` or `interrupted`), `command`, `kind`, `source` and `elapsed_seconds`.
- Prompt data: `prompt` (the prompt or spoken text passed to the command) and `prompt_sha256`
  (the SHA-256 hex digest of the prompt's UTF-8 bytes).
- Outcome and output metadata: `problem_type` (the problem slug on failure), `detail` (on failure
  under `store`: for `no-media` it holds the start of Muse's reply), `path`, `format`, `bytes`,
  `width`, `height`, `duration_seconds`, and `usage_before` and `usage_after` when `--cost` is
  passed.
- Request metadata: `tool_version`, `options` (aspect ratio, voice, speed, style
  text, custom voice name, and speaker names with their voices and styles), `input_files` (file name without folder, SHA-256 and size of each reference),
  `sha256` of the saved file, and `conversation` (the id of the side chat a prompt went to).

No row is written for runs refused before generation starts:

- Invalid input (command-line parse errors, prompt, script, aspect or attachment validation
  failures, and pre-flight output checks such as an existing `--out-file`, a file-like
  `--out-dir` name, or an unwritable output folder).
- Local lock contention (`busy` when another generation holds `generate.lock`).
- A weekly quota that is proven used up before the prompt is sent (`quota-exhausted`).
- A failed initial `--cost` usage reading before generation begins.

Once those checks pass, `musectl` inserts a `running` row before calling the browser driver for
generation, so later failures (such as a missing or expired session without `--cost`, a busy
chat, network or page errors, timeouts, capture failures or output mismatches) are recorded as
`fail` rows.

### File permissions

| Item | POSIX (macOS and Linux) | Windows |
|---|---|---|
| Home folder (`~/.musectl` or `MUSECTL_HOME`) | Created with mode `0700` and set to `0700` on each save of `session.json` and each sign-in, which also tightens an existing folder | On Python 3.12.4 and later, Python applies a restricted access list when `musectl` creates the folder with mode `0700` (measured on Python 3.12.11 and 3.13.7: inheritance disabled, full control for `SYSTEM`, `Administrators` and `OWNER RIGHTS` only); earlier Python releases ignore the mode. Existing folders keep their current permissions |
| `musectl-profile-*/` | Created by `tempfile.mkdtemp` with mode `0700`; modes of individual files created inside by Chromium are unknown | On Python 3.12.4 and later, created with the same restricted access list for mode `0700` (measured on Python 3.12.11 and 3.13.7); earlier Python releases ignore the mode. Permissions of individual files created inside by Chromium are unknown |
| `session.json` | Written to a `tempfile.mkstemp` file that is set to mode `0600` (owner read and write only) whatever the umask, then moved into place | Inherits NTFS permissions from the home folder; protected with the Windows Data Protection API for the current user |
| `history.db` | Created with mode `0600` before SQLite opens it, and set to `0600` on each connection | Inherits NTFS permissions from the home folder |
| `telemetry.db` | Created with mode `0600` before SQLite opens it, and set to `0600` on each write | Inherits NTFS permissions from the home folder |
| `voices.json` | Written to a temporary file created with mode `0600`, then moved into place | Inherits NTFS permissions from the home folder |
| `custom-voices.json` | Written to a temporary file created with mode `0600`, then moved into place | Inherits NTFS permissions from the home folder |
| `generate.lock`, `login.lock`, `locks/*.lock`, `account` | Created with default file permissions (subject to the process umask) | Inherits NTFS permissions from the home folder |
| Generated output files | Created with default file permissions (subject to the process umask) | Follow inherited NTFS permissions of the chosen output folder |

`musectl` protects `session.json` with the Windows Data Protection API for the current user on
Windows (other programs running as that user can still read it) and stores it as plain text on
macOS and Linux; it does not encrypt `history.db` or `telemetry.db`. It calls `os.chmod` on the home
folder on every platform; on Windows that call changes only the read-only attribute, not the
access list. On Windows, the restricted access list on `0700` folders comes from Python's `mkdir`
implementation in Python 3.12.4 and later and applies only when `musectl` creates a new folder.
On POSIX, the `0600` and `0700` creation modes are covered by unit tests; live runs on macOS
and Linux have not been measured against `muse.ai`.

## What musectl sends and to whom

Apart from Muse itself, `musectl` sends one thing, and only after `musectl telemetry on`: a weekly
report of the usage counters in `telemetry.db`, to
`https://musectl-telemetry.ffroliva.workers.dev/v1/report`, under the conditions in
[Weekly upload](#weekly-upload). The only URL configured in its browser driver is
`https://muse.ai`.

These commands open no browser and make no network requests:

- `musectl --help` and `musectl --version`
- `musectl docs` (and `musectl documentation`)
- `musectl demo`
- `musectl history list` and `musectl history clear --yes`
- `musectl voice custom create`, `musectl voice custom list` and `musectl voice custom delete`
- `musectl telemetry status`, `musectl telemetry show`, `musectl telemetry on` and
  `musectl telemetry off`
- `musectl auth logout`

Once `musectl telemetry on` has been run, each CLI command except `--help`, `--version`,
`musectl docs` and the `musectl telemetry` commands, including those above, can start the detached process that sends the weekly report, at
most once a day; the command itself does not wait for it.

Online commands reach Muse in one of two ways, chosen by `--transport` or `MUSECTL_TRANSPORT`
(see [Configuration](CONFIGURATION.md)): the browser transport, which launches Chromium, and the
Noise transport, which makes no browser. With `auto`, the Noise transport is tried first and the
browser is used only when it fails before anything is sent. `--debug-wire` prints the shape of the Noise
traffic (routes, key names and value types) to stderr and never a value, token, cookie or text.

### Sign-in verification

During interactive sign-in the browser supplies the cookies applicable to
`https://muse.ai/api/auth/check`. The command sends them directly to that endpoint
in a POST request with an empty JSON object when the cookie header changes.
It saves the browser state only after Muse accepts the cookies.

### Noise transport

`musectl auth status`, `musectl search` with `--live` and the `musectl chat` read and sync commands
(`list`, `show`, `sync`, `media`) use the Noise transport, as does `musectl auth login` after sign-in, to read the
session list and identify the account (not with `--transport browser`). With `--transport noise`,
`musectl voice tts`, `musectl image t2i` and `musectl video t2v` submit prompts and download
results over Noise. Generation uses the browser by default, as
`musectl chat send` and `musectl credits` always do. The Noise transport sends, in order:

1. Over HTTPS to `https://muse.ai`, with the cookie header built from `session.json`: `GET /`
   (the page that names the gateway and the virtual machine), then `POST /api/auth/check`,
   `POST /api/hatch/vm/wake` and `POST /api/hatch/token`. The last request carries the gateway
   address and the virtual machine name.
2. Over a TLS WebSocket to `wss://hatch.metaaivm.com/v1/noise`, secured with
   `Noise_XX_25519_AESGCM_SHA256`. The admission token, the notary token (when Muse issues one)
   and the virtual machine name are sent as query parameters of the WebSocket URL; the cookies
   are not sent to this host.
3. Inside that channel, requests to the routes `POST /api/ping`, `GET /api/session/list`,
   `GET /chat/history`, `GET /chat/search`, `GET /api/feed`, `POST /fs/library`, `POST /fs/list`,
   `POST /fs/stat`, `GET /fs/raw/<path>`, `GET /spaces/v2`, `GET /approvals`, `GET /goals`, `GET /goals/<id>`,
   `GET /tasks`, `GET /tasks/runs`, `GET /connectors`, `GET /connectors/<id>` and
   `GET /connectors/<id>/accounts`. The first two read account metadata;
   `/chat/history` reads conversations, `/chat/search` carries the words given to `musectl search` with
   `--live`, and `/api/feed` reads Feed items. The Feed request sends
   `UTC` as the `timezone` parameter unless `--timezone` is given.
   Library and workspace commands send the selected view, page limit and offset, or the supplied
   workspace path. `library get` and `files get` also read file bytes into the chosen local output
   folder. No prompt or generated content is sent by these commands.
4. With `--transport noise`, `voice tts`, `image t2i` and `video t2v` send `POST /chat/stream` inside that
   channel. It carries the prompt text, a fixed id made from the account key (`node_id`) and, with
   `--chat`, the id of the side chat. The result is then read through the history and file routes above.

`musectl feed sync` uses the Noise transport and sends the request to `GET /api/feed` with the
`timezone` parameter described above.

`musectl voice list` uses the Noise transport on its first run and with `--refresh`, and sends
`GET /api/voice/available-voices` with no parameters. Other runs send nothing.

`musectl approvals list` uses the Noise transport to read the requests that wait for the user's approval, and
sends nothing else. It prints the title, question and explanation that Muse shows for a request, which can hold
private text. Muse's reply also holds the full content of what it wants to send or do, and requests answered
before; musectl prints neither and stores nothing of the reply. `--debug-wire` shows only the size of this reply, without key
names.

`musectl goals`, `musectl tasks` and `musectl connectors` use the Noise transport to read the
account's goals, scheduled tasks, task runs, connectors and a connector's linked accounts. They send
the id given on the command line, if any, and for `tasks runs` the limit. They print selected fields
of the reply and store none of it on disk. `musectl tasks pause` and `musectl tasks resume` also send
the id in one `POST` request without a body, and read the task list before and after it. The question
that they ask at a terminal shows the title of the task.

`musectl chat delete` uses the Noise transport to read the whole chat list before and after one
`POST /session/delete` request, which carries the id of the chat. At a terminal it shows the title and
the last update of the chat. It then deletes the chat's messages, title, position and search words from
this profile's `cache.db`, whatever `MUSECTL_HISTORY` is set to. It does not delete the generation history
(`history.db`), which holds the prompts and file paths of generations, the files already downloaded, or the
copy in another profile. A `chat sync` or `chat show` that runs at the same time can write the copy back;
running the command again removes it. When the deleted chat was the main chat before, messages of the present
main chat that were cached under it are deleted with it; `musectl chat sync` reads the latest ones again. Any program that can run commands, an AI agent included, can
delete a chat with `--yes`. In one live test, an image made in the chat was still in the Muse Library
about 10 minutes after the deletion.

`musectl library list`, `musectl library get`, `musectl files ls`, and `musectl files get` use the
Noise transport. Listing sends a library preset and paging values, a workspace path, or the Spaces
list query. Downloads send the
selected workspace paths and save returned bytes to the chosen output folder; the URLs embedded
in library media metadata are not used or printed.

The session cookies, the tokens and the gateway address are held in memory and are never written
to a log or an error message. What Muse stores or retains about these requests is unknown to
`musectl`.

### Browser transport

Browser commands launch Chromium and navigate to `https://muse.ai`:

| Command | Browser mode | Data sent via Chromium |
|---|---|---|
| `musectl auth login` | Visible window using a new temporary `musectl-profile-*/` folder | Credentials and input entered by the user during sign-in; `musectl` does not ask for, read or store a password. Reads the browser context's `storage_state()`, keeps only cookies whose domain is `muse.ai` or a subdomain of it and the origin storage of origins on those hosts, and saves that to `session.json`; cookies and origin storage of other sites used during sign-in are dropped, and their cookie domain names (never values) are printed |
| `musectl auth status` | Headless with `session.json` | Saved browser storage state from `session.json` |
| `musectl credits` | Headless with `session.json` | Saved browser storage state; opens Settings to read weekly usage and additional token balance |
| `musectl settings show` | Headless with `session.json` | Saved browser storage state; opens Settings and the sections General, Browser, Permissions, Data controls, and Voice and avatar, and changes nothing. It prints the theme colour, the cloud browser and approval permissions, the model improvement switch, the voice name and the live avatar switch; devices, connected apps, e-mail addresses, phone numbers and plan data are not output |
| `musectl settings set` | Headless with `session.json`, then one or two more headless browsers that read the setting back | Saved browser storage state; opens the section that holds the setting and makes at most one changing click, unless the value is already set; for `voice`, it also types the voice name into the search box of the voice picker. Plan, payment, reset, export and sign-out controls are never used |
| `musectl voice tts` | Headless with `session.json` | Saved browser storage state plus the formatted prompt containing the spoken text (inline or from `--text-file`) and `--voice` or `--speaker` values; after a text reply without the media, also reads Settings once; with `--cost`, also reads Settings before and after generation |
| `musectl image t2i`, `musectl image i2i` | Headless with `session.json` | Saved browser storage state, formatted prompt (with `--aspect` wording if given), and any `--ref` image files; after a text reply without the media, or with `--cost`, also reads Settings |
| `musectl video t2v`, `musectl video i2v`, `musectl video r2v` | Headless with `session.json` | Saved browser storage state, formatted prompt (with `--aspect` wording if given), and any source image, `--initial-frame` or `--ref` image files; after a text reply without the media, or with `--cost`, also reads Settings |
| `musectl chat send` | Headless with `session.json` | Saved browser storage state and the message text; the message and reply remain in the account's `muse.ai` chat history and are not written to `history.db` or `cache.db` |

Attached files (`--ref` on `musectl image i2i` and `musectl video r2v`, and the source image or
`--initial-frame` on `musectl video i2v`) are uploaded unmodified as stored on disk, including
the file name and any metadata embedded inside the file (such as EXIF camera or location data).

While a page is open, Chromium sends standard browser requests (including any matching cookies
from `session.json`) and loads whatever assets or third-party endpoints the `muse.ai` web
application requests. Which secondary hosts `muse.ai` contacts, and what Meta or `muse.ai`
stores, logs, retains or does with account data, prompts, uploaded images or generated media,
is unknown to `musectl`. Prompts, uploaded attachments and generated results also remain in the
account's `muse.ai` chat history.

Apart from the weekly report described in [Weekly upload](#weekly-upload), `musectl` sends
nothing to the `musectl` maintainers, GitHub or PyPI when commands run. Only `musectl update`, when a
person or script runs it, contacts PyPI, or the index `uv` is set to
use, and Playwright's download server.

## Controlling run history

Run history is controlled by the `MUSECTL_HISTORY` environment variable, which accepts three
values: `store` (default), `redacted` and `off`. An empty value counts as unset. With any other
value a generation command fails with exit code 2 before anything is sent; commands that write no
history, among them `history list`, `history clear` and `auth logout`, run as usual.

| Value | Writes `history.db` | Stores `prompt` and `detail` | Stores `prompt_sha256` and run metadata |
|---|---|---|---|
| `store` | Yes | Yes | Yes |
| `redacted` | Yes | No (`null`) | Yes |
| `off` | No | No | No |

`MUSECTL_HISTORY` controls only `history.db`. A prompt passed on the command line still stays
in the shell's command history and is visible in operating system process lists while the
command runs, whatever `MUSECTL_HISTORY` is set to. For `musectl voice tts` and `musectl chat send`,
`--text-file` avoids placing the text on the command line; the image and video commands accept prompts
only as command-line arguments.

### Switch history off

Set `MUSECTL_HISTORY=off` in the shell environment:

```sh
export MUSECTL_HISTORY=off
```

In PowerShell:

```powershell
$env:MUSECTL_HISTORY = "off"
```

When `MUSECTL_HISTORY=off`, generation commands do not create or update `history.db`, and
`musectl history list` prints `No history.` without reading the database. Switching history
off does not delete an existing `history.db`; clear stored rows with
`musectl history clear --yes`.

### Keep prompts out of history

Set `MUSECTL_HISTORY=redacted`:

```sh
export MUSECTL_HISTORY=redacted
```

In PowerShell:

```powershell
$env:MUSECTL_HISTORY = "redacted"
```

In `redacted` mode, `prompt` and `detail` are stored as `null`. Timestamps, command name,
status, failure slug (`problem_type`), output file `path`, media dimensions and size, usage
percentages, the request metadata and the unsalted `prompt_sha256` hash are still stored. Earlier rows written under
`store` are not rewritten automatically; remove them with `musectl history clear --yes`.

### List history

```sh
musectl history list
musectl history list --limit 50
musectl history list --failed --json
musectl history show 12
```

`musectl history list` runs offline, shows the latest 20 runs by default (newest first), and
accepts `--limit`, `--failed` and `--json`.

A run's `status` is `running`, `ok`, `fail` or `interrupted`. A run that is stopped with `Ctrl+C`,
`SIGTERM`, `Ctrl+Break` or a cancelled MCP call records `interrupted` itself. A run whose process
was killed cannot; the next `history list`, or the next generation of the profile, finds that no
process holds the generation lock and marks the run `interrupted`. Its `finished_at` is then the
time of that check, not the time the process ended, and `elapsed_seconds` stays 0. The prompt of an
interrupted run may have reached the chat. `--failed` includes interrupted runs.

### Clear history

```sh
musectl history clear --yes
musectl history clear --yes --json
```

`musectl history clear --yes` runs offline and requires `--yes` (without `--yes`, it exits
with code 2). It deletes all rows in `runs` even when `MUSECTL_HISTORY=off`. SQLite runs with
`PRAGMA secure_delete = ON`, which overwrites deleted prompt bytes inside `history.db` with
zeroes; this does not cover the SQLite rollback journal (`history.db-journal`). If `history.db`
is corrupt or not a valid SQLite database, the command removes `history.db` and any `-wal`,
`-shm` and `-journal` side files; if any of those files cannot be removed, it fails with exit
code 2 (`invalid-input`) instead of reporting success. Clearing history does not remove
generated output files or `muse.ai` chat history.

## Local usage telemetry

`musectl` records aggregated weekly integer counters in `telemetry.db` inside the home folder
(`~/.musectl` or `MUSECTL_HOME`), separate from `history.db`. With consent, completed weeks are
sent once a week as described in [Weekly upload](#weekly-upload).

### What is recorded and what is excluded

Each row in the `counters` table holds an ISO-8601 week (`YYYY-Www` in UTC), a metric name, a
bounded key and an integer count:

- `command`: leaf command path from the parser (for example `history list`), or the MCP tool name.
- `flag`: declared long option names passed on the command line (never option values or
  positional arguments).
- `exit`: `<exit code>:<problem slug or ok>`.
- `duration`: coarse bucket (`<10s`, `<1m`, `<5m` or `5m+`).
- `surface`: `cli` or `mcp`.
- `transport`: `noise`, `browser` or `cache` when reported by a command; omitted otherwise.
- `fallback`: `used` when an engine fallback occurs; omitted otherwise.
- `crash`: for unexpected exceptions only, the exception class name and the innermost traceback
  frame's function name when that frame's module starts with `musectl.` (otherwise `<external>`).

Prompts, spoken text, option values, file paths, exception messages, cookies, tokens, URLs,
account details and machine identifiers are never stored in `telemetry.db`.

Recording is skipped without importing `sqlite3` or touching `telemetry.db` for `--help`,
`--version`, `musectl docs` (and `musectl documentation`), `musectl telemetry` commands,
command-line parse errors, and whenever telemetry is disabled. Recording is fail-open: SQLite
waits at most 0.2 s and any storage error is ignored without changing command exit codes, stdout
or stderr. Rows older than 53 ISO weeks are deleted on write.

### Weekly upload

The report for one ISO week holds `schema`, a random `report_id` that is new for each report, the
`week`, the `musectl` `version`, the `python` version (major and minor), the `os` (`windows`,
`linux`, `darwin` or `other`), the `arch` (`x86_64`, `arm64` or `other`), and the week's counters
by metric: `commands`, `flags`, `exits`, `durations`, `surfaces`, `transports`, `fallbacks` and
`crashes`. Each count is an integer from 1 to 1,000,000; a metric with no counts is left out.
Nothing else from `telemetry.db` and nothing from `history.db` or `cache.db` is sent. The
report carries no account identifier, prompt, path, conversation identifier or machine
identifier.

When a report is sent:

- A one-time notice is printed on stderr after a command, only when stderr is a terminal,
  local telemetry is enabled and `CI` is not set. Its time is recorded in `telemetry.db`.
- Nothing is sent until `musectl telemetry on` has been run, on every machine. That command
  prints what is sent, records the notice as seen in `telemetry.db`, creating it if needed, and
  records the consent in `telemetry.consent`. Local counting does not depend on it and stays on
  until it is turned off. An installation whose earlier notice announced an upload that needed
  no consent, and that has no consent on record, sends nothing and prints the notice once more.
- Only completed ISO weeks that start after the notice, after the last `musectl telemetry on`
  and after the consent are sent, no earlier than one day after the week ends, oldest first, one report per week, and at most one attempt per day.
- After a CLI command records its counters, a check reads `telemetry.db`; when a week is due it
  starts a detached `musectl` process that sends the report with a 5-second timeout and does not
  follow redirects. The command neither waits for that process nor changes its exit code, output
  or errors because of it. Only CLI commands show the notice and start an upload: MCP tool calls
  are counted but never show the notice or start an upload.
- A reply of 410 stops all uploads from that `telemetry.db` for good. A reply of 408, 429 or
  5xx, or a network error, leaves the week to be tried again on a later day. Any other reply
  closes the week. A week more than 8 weeks before the current week, which the endpoint
  refuses, is closed without being sent.

The endpoint adds each accepted report to weekly totals and keeps only those totals, together
with the two-letter country code that Cloudflare derives from the connection. It remembers each
`report_id` for 63 days, so that a retried report is counted once, and keeps no IP address or
other request detail.

`musectl` only sends reports; it has no request that deletes them. A report carries no account or
installation identifier and the endpoint keeps only totals, so what has been sent cannot be
deleted for one installation.

`musectl telemetry show` prints the exact JSON body of the next report that would be sent, or
says why none will be sent. Without consent, it names
`musectl telemetry on` and also prints a preview built from the recorded weeks, labelled as a
report that is sent only after consent, for weeks that start after it; the sender itself still
waits for consent. It applies the same rules as the sender, only reads `telemetry.db`, and
shows `<assigned when sent>` as the `report_id` of a week whose report has not been prepared
yet. `musectl telemetry status` says whether the upload is on and, if not, why.

No upload is ever made while `MUSECTL_TELEMETRY=0`, `DO_NOT_TRACK=1` or `telemetry.off` is in
effect, while `CI` is set, before the notice has been shown, or before
`musectl telemetry on`. `musectl telemetry off` also deletes `telemetry.consent`.

### Inspecting and disabling local telemetry

Local telemetry can be inspected offline and disabled through environment variables or the
`telemetry.off` sentinel file in the home folder. `musectl telemetry on` also records consent to
the weekly upload, so running it to turn counting back on allows the
[weekly upload](#weekly-upload):

```sh
musectl telemetry status
musectl telemetry show --weeks 4
musectl telemetry off
musectl telemetry off --delete
musectl telemetry on
```

Set `MUSECTL_TELEMETRY=0` (or `false`, `off` or `no`) or `DO_NOT_TRACK=1` (any non-empty value
other than `0`) to disable recording in the shell environment:

```sh
export MUSECTL_TELEMETRY=0
export DO_NOT_TRACK=1
```

In PowerShell:

```powershell
$env:MUSECTL_TELEMETRY = "0"
$env:DO_NOT_TRACK = "1"
```

`musectl telemetry off` creates `telemetry.off` in the home folder. Passing `--delete` also
removes `telemetry.db` and its `-wal` and `-shm` side files while keeping `telemetry.off` so
recording stays off. `musectl telemetry on` removes `telemetry.off`; it does not override
`MUSECTL_TELEMETRY` or `DO_NOT_TRACK` and reports if either keeps telemetry disabled.

## What `auth logout` removes

```sh
musectl auth logout
musectl auth logout --profile work --yes
musectl auth logout --json --yes
```

`musectl auth logout` opens no browser. It deletes the whole folder of one profile,
`profile_<name>/`: the profile named by `--profile`, or else the one in use. It asks for
confirmation on a terminal; `--yes` (`-y`) skips the question. Without `--yes`, when standard input
is not a terminal or with `--json`, it exits 2 and removes nothing. It removes, in this order:

1. `profile/` and the sign-in profiles: any `musectl-profile-*/` folder left by a killed
   sign-in, and the profiles of earlier releases that hold Chromium's `Default/` folder, which
   are `profile/` and those of the 0.2.0 release candidate, named `profile-` followed by eight characters from
   `a`-`z`, `0`-`9` and `_`
2. leftover `session-*.tmp` files
3. `session.json`
4. `profile_<name>/`, with everything left in it, `history.db` and `cache.db` included

While `musectl auth login` or a generation is running for the profile or its account,
`musectl auth logout` removes nothing and fails with exit code 11 (`busy`).

The credentials go first on purpose: if a file cannot be removed (for example, because a browser
window or another `musectl` process holds it open), the command fails with exit code 11 (`busy`)
and can be run again. A stored `MUSECTL_PROFILE` in `<home>/.env` that names the deleted profile
is removed.

It keeps the other profiles, `.env`, `voices.json`, `custom-voices.json`, `telemetry.db`, `telemetry.off`, `locks/` and
generated output files. It does not revoke the session on `muse.ai`: on macOS and Linux, or under
the same Windows user account, any copy of `session.json`
made earlier may keep working until `muse.ai` ends the session.

## Documentation website

The documentation site at `https://ffroliva.github.io/musectl/` is a static site built with
MkDocs and Material for MkDocs.

### What the site loads

- **One third-party script.** Every built page loads the Cloudflare Web Analytics beacon,
  described under [Web analytics](#web-analytics). Apart from that one tag, the built HTML pages
  and stylesheets load only assets hosted on the site itself. There is no Google Analytics.
- **No third-party fonts.** External fonts are disabled in `website/mkdocs.yml` (`font: false`),
  and the display typeface (`Bricolage Grotesque`) is self-hosted under `assets/fonts/`; body and
  code text use system fonts.
- **No GitHub API calls.** The repository link template omits `data-md-component="source"`, so
  the theme does not request repository metadata from `api.github.com`.
- **Local search and command builder.** Documentation search runs in the browser against
  `search/search_index.json`. The home-page command builder fetches only same-origin
  `javascripts/commands.json` and sends nothing that a visitor types. Sample audio, images and
  video clips are served from the site itself.

Hyperlinks to external sites (such as GitHub, PyPI and `muse.ai`) are plain links that load
only if clicked. What server-side access logs or telemetry the hosting provider (GitHub Pages)
collects is outside the site's code and is unknown here.

### Web analytics

The beacon is the script `https://static.cloudflareinsights.com/beacon.min.js`, served by
Cloudflare, with a site token that is public by design. It concerns the website only; `musectl`
itself does not load it.

Cloudflare states the following:

- The beacon [collects timing metrics](https://developers.cloudflare.com/web-analytics/data-metrics/data-origin-and-collection/)
  about page loads. For a site that is not proxied through Cloudflare, as is the case here, it
  sends them to `https://cloudflareinsights.com/cdn-cgi/rum`.
- [Cloudflare Web Analytics](https://www.cloudflare.com/web-analytics/) "does not use any
  client-side state, such as cookies or localStorage, to collect usage metrics", and does not
  fingerprint individuals by IP address, User Agent string or any other data for the purpose of
  displaying analytics.

The tests block both Cloudflare hosts, so these statements are not verified by this project.
What Cloudflare records about the requests on its servers is unknown here.

### What the site stores in the browser

This list covers the site's own scripts, measured with the analytics beacon blocked. For the
beacon, see [Web analytics](#web-analytics).

- **Cookies:** none are set by the site's own scripts or the theme bundle.
- **`localStorage`:** Material for MkDocs writes `<base-path>.__palette` (for example
  `/musectl/.__palette` on the published site, or `/.__palette` at the root) on initial page
  load with the active light or dark colour scheme, and updates it when the colour scheme
  toggle is used. The theme bundle also contains storage helpers for `.__tabs` (linked content
  tabs; no page on this site currently uses content tabs) and `.__announce` (dismissed
  announcement bars; none are configured).
- **`sessionStorage`:** the theme bundle contains code for `.__outdated` (version banners; not
  configured) and `.__source` (repository stats cache; unused because GitHub API fetches are
  disabled). Loading and browsing the site makes these scripts write no `sessionStorage` keys.
- **`indexedDB`:** not used.

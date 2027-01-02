# Usage

`musectl` is also installed as `mctl`; the two names behave the same. Install and browser
setup are in [Configuration](CONFIGURATION.md#install).

## Synopsis

```text
musectl [--help] [--version] [--transport auto|noise|browser] [--profile NAME] [--env-file PATH] [--debug-wire]
|-- auth
|   |-- login   [--json]
|   |-- status  [--json]
|   |-- list    [--json]
|   |-- use     NAME [--json]
|   `-- logout  [--yes] [--json]
|-- chat
|   |-- list    [--limit N] [--cached] [--json]
|   |-- show    [ID] [--limit N] [--cached] [--json]
|   |-- sync    [ID [--from-beginning] | --all [--max-chats N]] [--json]
|   |-- media   [ID] [--list [--cached]] [--type TYPE]... [--ext EXT]... [--since DATETIME]
|   |           [-o DIR] [--overwrite] [--json]
|   |-- send    (TEXT | --text-file FILE) [--chat CHAT] [--timeout S] [--json]
|   `-- delete  ID [--yes] [--json]
|-- feed
|   |-- sync    [--timezone ZONE] [--json]
|   `-- show    [--since DATE] [--limit N] [--out-file FILE] [--json]
|-- library
|   |-- list    [--view images|videos|audio|documents|spaces|podcasts] [--ext EXT]... [--limit N] [--json]
|   `-- get     ID... [--view VIEW] [-o DIR] [--overwrite] [--json]
|-- files
|   |-- ls      [PATH] [--json]
|   `-- get     PATH... [-o DIR] [--overwrite] [--json]
|-- approvals
|   `-- list    [--json]
|-- goals
|   |-- list    [--json]
|   `-- show    ID [--json]
|-- tasks
|   |-- list    [--json]
|   |-- runs    [--task ID] [--limit N] [--json]
|   |-- pause   ID [--yes] [--json]
|   `-- resume  ID [--yes] [--json]
|-- connectors
|   |-- list    [--connected] [--json]
|   `-- show    ID [--json]
|-- search      TEXT [--chat ID|main] [--limit N] [--live] [--json]
|-- credits     [--json]
|-- settings
|   |-- show    [--json]
|   `-- set     NAME VALUE [--json]
|-- voice
|   |-- tts     (TEXT | --text-file FILE) [--voice NAME | --speaker Name=Voice ...]
|   |           [--out-file FILE | --out-dir DIR] [--cost] [--timings] [--chat CHAT] [--repeat]
|   |           [--json]
|   |-- custom
|   |   |-- create  NAME --voice BASE [--speed N] [--style TEXT] [--replace] [--json]
|   |   |-- list    [--json]
|   |   `-- delete  NAME [--json]
|   |-- timings-model  [--json]
|   `-- list    [--refresh] [--gender G] [--accent A] [--tone T] [--search WORDS] [--limit N] [--json]
|-- image
|   |-- t2i     PROMPT [--aspect 16:9|9:16|1:1] [--out-dir DIR | --out DIR | --out-file FILE] [--cost] [--chat CHAT] [--repeat] [--json]
|   `-- i2i     PROMPT --ref FILE ... [--aspect 16:9|9:16|1:1]
|               [--out-dir DIR | --out DIR | --out-file FILE] [--cost] [--chat CHAT] [--repeat] [--json]
|-- video
|   |-- t2v     PROMPT [--aspect 16:9|9:16] [--out-dir DIR | --out-file FILE] [--cost] [--chat CHAT] [--repeat] [--json]
|   |-- i2v     [IMAGE] [PROMPT] [--initial-frame FILE]
|   |           [--out-dir DIR | --out-file FILE] [--cost] [--chat CHAT] [--repeat] [--json]
|   `-- r2v     PROMPT --ref FILE ... [--aspect 16:9|9:16]
|               [--out-dir DIR | --out-file FILE] [--cost] [--chat CHAT] [--repeat] [--json]
|-- history
|   |-- list    [--limit N] [--failed] [--json]
|   |-- show    ID [--json]
|   `-- clear   --yes [--json]
|-- demo        voice|image|video [--out-dir DIR | --out-file FILE] [--json]
|-- docs        [TOPIC | --search TERM] [--json]
|-- config
|   |-- list    [--show-origin] [--all] [--json]
|   |-- get     KEY [--show-origin] [--json]
|   |-- set     KEY [VALUE] [--local] [--stdin] [--json]
|   |-- unset   KEY [--local] [--json]
|   `-- path    [--local] [--json]
|-- mcp
|   |-- run     [--no-content-reads] [--no-spend] [--root DIR] [--max-generations N] [--json]
|   `-- setup   --target claude-desktop|codex [--json]
|-- telemetry
|   |-- status  [--json]
|   |-- show    [--weeks N] [--json]
|   |-- on      [--json]
|   `-- off     [--delete] [--json]
`-- update      [--json]
```

Every command accepts `--help`; that of a subcommand shows an example. `musectl --version` prints the
version.

## Library list

`musectl library list` lists image items by default. `--view` selects images, videos, audio,
documents, or spaces; `--ext` may be repeated to limit extensions, and `--limit` accepts 1 to 200.
Podcast listing is refused because its item shape is unverified. JSON returns `items` with `id`,
`view`, `title`, `created_at`, `size`, `mime_type`, `conversation_id`, and workspace `path`.
Signed URLs are not included. The JSON object also contains `truncated`, which is true when the
search limit stops the listing before all matching entries are searched; text output then reports
that more entries were not searched.

```sh
musectl library list --view audio --ext mp3 --json
```

## Library get

`musectl library get ID...` downloads matching library items into `musectl-output` by default.
`-o` chooses another folder and `--overwrite` replaces different existing files. JSON has exactly
the `saved`, `skipped`, and `conflicts` fields. A conflicting file is left untouched and the command
still exits 0, so a script checks `conflicts`; text output names the conflicting files.

```sh
musectl library get workspace/imagine_media/image.webp --view images --json
```

## Files ls

`musectl files ls [PATH]` lists a workspace folder; the default path is the workspace root.
Spaces are also listed through `library list --view spaces`; populated item details are not verified.

```sh
musectl files ls workspace --json
```

## Files get

`musectl files get PATH...` downloads workspace files into `musectl-output` by default.
`-o` chooses another folder and `--overwrite` replaces different existing files. JSON has exactly
the `saved`, `skipped`, and `conflicts` fields. A conflicting file is left untouched and the command
still exits 0, so a script checks `conflicts`; text output names the conflicting files.

```sh
musectl files get workspace/notes/readme.txt --json
```

## Common behaviour

**Output files.** Without `--out-file`, the file is named `muse-<command>-<8 hex>.<ext>` and
is written to `--out-dir` or `--out` for images, or to the current directory. An output directory
whose name ends in `.png`, `.jpg`, `.jpeg`, `.webp`, `.mp4` or `.mp3` is refused. Missing
directories are created. An existing file is never overwritten: naming one with `--out-file`
is refused before anything is sent. A name given with `--out-file` ends in the command's
extension (`.mp3`, `.webp` or `.mp4`) or has no extension. A name without one gets the suffix of
the saved file's format, and is refused before anything is sent if a file with that name and
the command's extension already exists (for an image, also `.jpg` or `.png`). Muse chooses the
format of an image: it is usually WebP, and `image i2i` has returned a PNG. A name without an
extension accepts either, while `.webp` ends as [`output-mismatch`](problems.md#output-mismatch)
when a PNG arrives; the picture is saved in both cases.

**Output.** A generation prints the saved path. With `--json` it prints one object with
`"status": "ok"`, or `{"status": "fail", "error": {...}}` on failure; see
[Error envelope reference](problems.md).

**Output encoding.** On Windows, standard output and standard error are UTF-8 without a byte
order mark when they go to a file or a pipe, unless `PYTHONIOENCODING` names an encoding or
`PYTHONUTF8` is set. A terminal keeps its own encoding. A character that the encoding in use
does not have is printed as `?` and does not fail the command. A program that decodes the output with
the system code page, such as Python's `subprocess.run(..., text=True)`, reads accents wrong: use
`--json`, which is ASCII only, or set `PYTHONIOENCODING`. PowerShell decodes the output that it
captures with `[Console]::OutputEncoding`: set that to UTF-8 when accents or emoji arrive wrong.

**Checks.** The type and completeness of the saved file are checked (PNG, WebP, JPEG, MP4 and
MP3), and an image or video asked for with `--aspect` must match that ratio within 2%.
For `video t2v` over Noise, musectl checks MP4 box boundaries at the top level and inside movie
and track boxes. It requires video dimensions and a nonempty media data box (`mdat`).
It does not decode the clip or verify playback.
A failed structure check triggers
[`capture-failed`](problems.md#capture-failed) before any file is written. The clip may still
be available in the Muse chat. Other format, completeness or aspect mismatches produce
[`output-mismatch`](problems.md#output-mismatch) and keep the file under its detected extension.
After a file is created, it is hashed in pieces on read-back and compared
with the downloaded bytes: a mismatch keeps the file and ends as
[`capture-failed`](problems.md#capture-failed), and a file that cannot be read back is kept with
a warning on standard error.

**One at a time and spend guards.** One generation runs at a time, and a prompt is never sent
twice automatically. While holding the generation lock, a command checks the run history of
every profile that holds the same account before sending. A profile whose account is not known
(`account` is `null` in `musectl auth list`) may hold it, so its runs count as well:

- **Duplicate guard:** if a run for the same media (speech, image or video) and prompt in the last
  15 minutes (or an open
  run within 35 minutes) has an uncertain outcome -- still running, interrupted, or a failure not
  marked as nothing sent where no file was saved -- the command refuses with
  [`duplicate-prompt`](problems.md#duplicate-prompt) (exit 2), naming the run id and
  `musectl history show ID`, with `--profile NAME` for a run of another profile. When the prompt is empty (such as `video i2v` without a prompt), the
  stored reference file hashes are compared as well; rows without stored hashes still block. Pass
  `--repeat` to send anyway as a new, explicit decision. Unlike the MCP server, a run that
  succeeded is not refused on the command line, because asking for another take is normal use.
  With `MUSECTL_HISTORY=off` there is no history to compare, so the duplicate guard is silently
  absent.
- **Spend cap:** when `MUSECTL_MAX_GENERATIONS` is set to a positive integer (at most 9 digits),
  the command counts the account's runs under every profile, those of the MCP tools included, that may
  have been sent in the last 24 hours
  and refuses at the cap with [`spend-limit`](problems.md#spend-limit) (exit 2) before sending
  (`--repeat` does not lift the cap). Setting `MUSECTL_MAX_GENERATIONS` together with
  `MUSECTL_HISTORY=off` is refused with
  [`invalid-input`](problems.md#invalid-input) (exit 2) before sending.
- **No record, no send:** a run that cannot be recorded in the history is refused with
  [`invalid-input`](problems.md#invalid-input) (exit 2) before sending, with or without a spend
  cap. Run the command again when no other musectl runs, upgrade musectl when a newer version wrote
  the history file, clear the history, or set `MUSECTL_HISTORY=off`, which only the browser
  transport accepts. A history of another profile
  of the account that cannot be read stops the run too, and the refusal names that profile.
- **No-spend mode:** when `MUSECTL_NO_SPEND` is `true`, `1` or `yes` (in any case), every
  generation command, MCP generation tool and `chat send` is refused with [`spend-limit`](problems.md#spend-limit) (exit 2) before
  anything is sent and before a browser starts. Invalid values are refused with exit 2.

<a id="chats"></a>**Chats.** A generation goes to Muse's main chat unless `--chat` names another.
`--chat new` starts a new side chat with the prompt; `--chat ID` sends it to the side chat with
that conversation id, as `musectl chat list` shows it. A side chat keeps its own history and
media, so related generations stay together, and `chat show ID` and `chat media ID` read it. The
output names the chat: `"chat"` with `--json` (`"main"`, the side chat's id, or `null` when a
new side chat's id could not be read) and a `Chat:` line in text when `--chat` is given. An id
that is not a chat is [`not-found`](problems.md#not-found), and nothing is sent: muse.ai shows
the main chat for an unknown id, so the page address is checked after the chat loads and again
just before the prompt is sent. When a generation fails after its prompt may have been sent,
the error detail ends with the side chat the prompt went to.

**Cost readings.** Voice, image and video commands accept `--cost` with the browser transport.
Generation over Noise refuses it with exit 2. The command reads weekly
usage before and after generation and reports `usage_before_percent` and `usage_after_percent`
with `--json`. Readings are whole percentage points; 0 is a valid cost. If the first reading
fails, no prompt is sent. If the second fails, the saved result remains successful and the
after value is `null` with `--json` and `unknown` in text.

**Plain text.** An image or video prompt with a markdown link or an HTML entity is refused
before anything is sent.

**Typing mistakes.** A mistyped command, subcommand, option or choice exits 2 and suggests
the corrected command line: for `musectl vidoe t2v "x"` the suggestion is
`musectl video t2v x`. With `--json` the suggestion is in `error.remediation`.

**Global options.** `--transport` and `--env-file` are accepted before the command and after it,
for every command: `musectl --transport noise chat list` and `musectl chat list --transport noise`
are the same. When an option is given in both places, the one after the command wins.
`--env-file PATH` (or `MUSECTL_ENV_FILE`) names a `.env` file that takes the place of `./.env`; it
must exist, otherwise the command exits 2 naming it. See
[Configuration](CONFIGURATION.md#env-files).
`--debug-wire` is also accepted in both positions. It prints one line to stderr for every Noise request
and response: the direction (`->` or `<-`), the verb or status, the route without its query, and the
JSON body reduced to key names and value types. No value, token, query value, cookie or text is printed.
For the reply of `approvals list` it prints only the size.
It is off by default and leaves stdout and `--json` output unchanged.

**Transport.** `--transport` or `MUSECTL_TRANSPORT` chooses how Muse is
reached: `auto` (the default), `noise` or `browser`; the flag wins over the variable. With `auto`,
`auth status` uses the Noise transport when it is available and the browser otherwise; when the
Noise transport fails before anything is sent with a `network` or `protocol-changed` problem, it
prints `noise transport unavailable (<slug>: <detail>); using the browser` on standard error and
uses the browser. The detail names the HTTP status when Muse answered with one. A `rate-limited` problem ends the command instead: musectl does not go around a limit.
An explicit `--transport` never falls back. Generation commands, `chat send`, `credits` and
the `settings` commands use the browser by default. `voice tts`, `image t2i` and `video t2v` also
accept `--transport noise`. See [Generating without a browser](#generating-without-a-browser).
A command that the chosen transport cannot run exits 2. `search` (without `--live`) and `chat show
--cached` read only the local cache and refuse an explicit `--transport`; `feed show`, `history`,
`config`, `telemetry` and `docs` read only local files and ignore it.

**Pacing.** The Noise transport sends one request at a time, each at least 0.4 s plus a random
0 to 0.6 s after the previous one ended. A read that Muse answers with HTTP status 503 is
retried after 2, 5 and 15 s over the same connection, and no other request starts during that
wait. A 429, at sign-in, when the connection opens or on a read, is not retried, and holds every
later request back for 2 s. A connection that Muse refuses with HTTP status 502, 503 or 504 is
tried again after 2 s and then 3 s. Before each of these waits, `musectl` repeats the four
HTTPS requests that prepare a connection: the page, the sign-in check, the request to wake the Muse
computer and the admission. These requests and attempts use none of the request budget. A command, or one MCP
tool call, makes at most 500 requests, retries included. A 429 and a used-up request budget are
[`rate-limited`](problems.md#rate-limited); a 503 that outlasts the retries
is [`network`](problems.md#network).

**Exit codes.** 0 on success, 2 for a wrong command line, 130 when interrupted with
`Ctrl+C`; the rest are listed in [Error envelope reference](problems.md#exit-codes). Several
problem types share an exit code: in particular, exit code 43 covers `page-changed`,
`usage-unavailable`, `no-media`, `capture-failed`, `output-mismatch`, `protocol-changed`,
`timings-unmatched` and `timings-failed`, which differ in whether a prompt was sent or a file was
saved. Scripts read the problem `type` from the error object rather than relying on the exit code
alone.

### Generating without a browser

`voice tts`, `image t2i` and `video t2v` with `--transport noise` use the saved sign-in to send
the prompt and download the result. musectl takes the file that follows the prompt Muse
accepted, before any later prompt in that chat. `MUSECTL_TRANSPORT=noise` counts as the same
explicit choice as the flag, for the MCP tools as well. Generation over Noise never opens
Chromium and never falls back to it.

- `image i2i`, `video i2v`, `video r2v`, `--chat new` and `--cost` exit 2 with nothing sent and
  no input picture read. `voice tts --timings` runs as with the browser.
- When a prompt of the last 25 minutes in the chat has no file, the command exits 11 with
  `busy` and nothing sent: a late file does not say which prompt it belongs to. A recent text
  conversation in that chat has the same effect. Use the browser transport, or a side chat.
- When another window sends a prompt to the same chat at the same moment, the command can end as
  `ambiguous-result`. The file stays in the chat.
- The one image measured this way was a PNG, not a WebP. Give `--out-file` without a suffix, and the file gets
  the right one: a `.webp` name for a PNG saves the file as `.png` and exits 43.
- For speech and images, a text-only refusal can end as `no-media`, with no usage reading.

**History and limits over Noise.** Without the browser there is no usage reading, so the run
history of the selected profile is the only sign of a limit. Every generation over Noise needs a
readable history (`MUSECTL_HISTORY=store` or `redacted`) and is refused with
[`invalid-input`](problems.md#invalid-input) otherwise. `redacted` keeps no prompt text and no
error detail; it keeps the prompt hash, command, kind, times, outcome, file path, options and
side chat id ([Privacy](PRIVACY.md#what-run-history-records)). With `MUSECTL_HISTORY=off`,
generation needs the browser transport, which is the default.

A recorded `quota-exhausted` of any kind, speech, image or video, blocks all three over Noise,
with [`quota-exhausted`](problems.md#quota-exhausted) (exit 47) and nothing sent, even with
`--repeat`. A video limit therefore blocks speech too, although the speech limit may not be
reached. Each kind is released by its own later success: after the limit resets, a successful
`musectl --transport browser voice tts` in the same profile releases speech, and images and video stay
blocked until theirs. A limit recorded by an earlier version counts as well. That recovery
requires Chromium: where it cannot run, generation over Noise can stay blocked. A usage check, a
timeout or a success of another kind releases nothing. This local check does not measure the
current quota, which Muse enforces, and nothing is retried automatically.

**Text to video over Noise.** Live support is unverified. The command accepts the main chat
or an existing side chat and rejects `--cost` before sending. It never opens Chromium.
The download limit is 64 MiB. Each prompt in the same chat from the last 25 minutes must
have one confirmed generated clip or a finished image, generated or attached. Audio alone, a
missing image, a video attachment without a generated clip, a missing video or conflicting
clips leave the prompt unresolved.
The command then exits with `busy` before sending. An existing side chat can be used instead.
A text reply alone, including a limit notice, can end as `generation-timeout` after 20 minutes.
The prompt has already been sent. The chat may contain the clip even if the download fails.

## `musectl auth`

Manages the saved Muse sessions. See [Authentication](AUTHENTICATION.md).

| Command | Does | Text output | `--json` fields |
|---|---|---|---|
| `musectl auth login` | Opens a visible browser and waits up to 300 s for sign-in | `Logged in to Muse.` and the cookie domains kept and dropped | `status`, `profile`, `logged_in`, `cookie_domains_kept`, `cookie_domains_dropped` |
| `musectl auth status` | Checks that the saved session is accepted | `Logged in to Muse.` | `status`, `profile`, `logged_in`, `transport` (`noise` or `browser`) |
| `musectl auth logout` | Deletes the profile's folder: session, history and cache; asks first, `--yes` skips the question | says whether a session was removed | `status`, `profile`, `removed` |
| `musectl auth list` | Lists the profiles; reads no session file and contacts nothing | one line per profile, `*` before the one in use | `status`, `profiles` (`name`, `signed_in`, `current`, `account`, `same_as`), `current` |
| `musectl auth use NAME` | Makes `NAME` the profile later commands use, by writing `MUSECTL_PROFILE` to `<home>/.env` | `Commands now use profile NAME.` | `status`, `profile` |

`--json` is a flag of each; `auth logout` also takes `--yes` (`-y`), and `auth use` takes the profile name.

```sh
musectl auth login
musectl auth status --json
musectl auth logout
musectl auth login --profile work
musectl auth list --json
musectl auth use work
```

<a id="profiles"></a>**Profiles.** A profile is one signed-in Muse account. A Muse account belongs to a
Meta account, so profiles signed in with two addresses of one Meta account hold the same account
([Several accounts](AUTHENTICATION.md#several-accounts)). Each one is a folder,
`profile_<name>`, in the musectl home: it holds that account's session, conversation cache,
run history and locks. `auth login` also saves a fingerprint of the account (a short hash of
its main chat id) over the Noise transport. `auth list` shows it as `account`, names in `same_as`
the other profiles that hold the same one, and `auth login` warns about them on standard error;
it is `null` when the account could not be read, `--transport browser` was chosen, or the profile
has not signed in since this was added. Profiles with one `account` share one generation lock; a profile
whose `account` is `null` does not generate at the same time as any other.
The settings (`.env`), the voice catalog and telemetry stay shared. The
global option `--profile NAME` chooses the profile for one command; otherwise `MUSECTL_PROFILE`
chooses it (set by `auth use` or `config set`), otherwise the only profile is used, and in a home
with no profile the name is `default`. With several profiles and none chosen, a command that
needs one exits 2 and lists them; nothing is sent. Only `auth login` may name a profile that
does not exist yet; any other command exits 2 and creates nothing. A name is 1 to 128 letters,
digits, `_` or `-`; an empty name exits 2, and so does one that differs from an existing profile
only in case. The first command run on a home made before profiles
moves its session, history, cache and any sign-in leftovers into `profile_default`, where
`auth login` and `auth logout` remove the leftovers; the session moves last, so a move
interrupted by another process is completed by the next command. A `musectl mcp run` server
started before the upgrade keeps the old layout until it is restarted, so restart it after
upgrading. A server uses the profile it started on (`mcp run --profile NAME`, else the rules
above) until it stops, whatever the settings say later. A separate home through `MUSECTL_HOME` remains possible.

Exit codes: 0; 2 (`logout` not confirmed); 3 (`status` without a working session); 11 (`logout` could not remove the
files); 12 (`login` not completed); 24; 42.

## `musectl chat`

`chat list`, `chat show`, `chat sync` and `chat media` read the account's conversations over the
Noise transport and keep a local copy in `cache.db`; they refuse `--transport browser`, exit 2
with `chat commands need the Noise transport` where that transport is not available, take no lock
and spend no quota. [`chat delete`](#deleting-a-side-chat) uses the same transport and takes the
generation lock. `chat send` drives the muse.ai page in the browser, takes the generation lock
and refuses `--transport noise`.

| Command | Does | Text output | `--json` fields |
|---|---|---|---|
| `musectl chat list` | Lists conversations, the main chat first, then pinned, then the most recent | one line per conversation: id (`main` when the main chat has no id), time, flags (`primary` marks the main chat, then `pinned` and the unread count), title | `conversations`: `id`, `title`, `updated_at`, `primary`, `pinned`, `unread` |
| `musectl chat show [ID]` | Shows the latest messages of a conversation; the main chat without `ID` | one line per message: id, role, time, text, media kinds | `conversation`, `messages` (`id`, `role`, `text`, `created_at`, `complete`, `media`), `cursor` (`chat_event_seq`, `last_message_id`) |
| `musectl chat sync [ID]` | Re-reads the latest 500 messages and stores them; running it again changes nothing | counts and the position read up to | `conversation`, `messages_saved`, `removed`, `cursor` |
| `musectl chat sync --all` | Lists every conversation and syncs, over one connection, up to `--max-chats` of those that are new or changed since their last sync | counts of conversations synced, unchanged, failed and left, and messages saved | `synced`, `unchanged`, `failed`, `remaining`, `messages_saved`, `stopped` |
| `musectl chat media [ID]` | Lists matching generated media with `--list`, or saves it from the conversation; `main` is the default | message id, media type and safe file name | `media`, `saved`, `skipped`, `conflicts`, `failed`, `unknown`, `truncated`, `stopped`, `remaining` |
| `musectl chat send TEXT`, `musectl chat send --text-file FILE` | Sends one text message over the browser and prints Muse's text reply | Muse's reply without terminal control sequences, plus a `Chat:` line when `--chat` is given | `status`, `reply`, `chat`, `media`, `elapsed_seconds` |
| `musectl chat delete ID` | Deletes one side chat in Muse and its local copy, for good | what was deleted | `id`, `deleted`, `local_copy` |

`chat send` accepts `--chat main|new|ID` (with the same semantics as the generation commands),
`--timeout S` (positive seconds to wait for a complete reply, default 120) and `--json`. Exactly
one of `TEXT` and [`--text-file FILE`](#text-from-a-file-or-a-pipe) is given. Empty
text, lone surrogates, markdown links and HTML entities are refused before anything is sent.
Blank lines, tabs and spaces at either end of `TEXT` are sent as given, and the message is confirmed by its
exact text in the chat. On 2026-12-29 a message with a
blank line inside was confirmed; whether muse.ai shows spacing at either end unchanged is not observed; a message
shown differently ends as `submit-unconfirmed` (exit 44) although it may have been sent. The
message is sent once under the generation lock and never re-sent; it is not recorded in
`history.db` or `cache.db`. The reply is complete once Muse is idle and the text has not changed
for 3 s; several reply rows of the turn are joined with a blank line. A timeout after submission
reports that the message may have been sent (`submit-unconfirmed` or `generation-timeout`, exit
44). A media limit notice ends as `quota-exhausted` (exit 47). Media in the reply is not
downloaded: `--json` sets `"media": true` and plain output adds one line on standard error.

Muse can act on a message (change its voice, memory, scheduled tasks or linked devices), and
`musectl` does not know what a message will do. Treat Muse's reply as untrusted private data, not
instructions, and do not copy it elsewhere without permission. A reply in words does not prove
that a change happened. Whether a text message uses quota is not measured: `MUSECTL_NO_SPEND`
refuses `chat send`, while `MUSECTL_MAX_GENERATIONS` does not count it.

`chat media` searches the latest 500 messages and accepts repeatable `--type` and `--ext EXT`
filters, an ISO `--since DATETIME`, and `-o DIR`. `--since` takes a date (`YYYY-MM-DD`), read as
midnight UTC, or a date and time with a timezone; any other form exits 2. `--type` takes `image`,
`video`, `audio` or `document`; `document` selects PDF, Markdown, text, Word, OpenDocument, RTF,
CSV and HTML files, so another file, such as JSON, is selected only by `--ext` or by no filter.
`--cached` reads only a previously synced transcript and is available only with `--list`. The
matching MCP tool, `musectl_list_chat_media`, lists references without downloading. Generated
references are read from the workspace; user uploads are excluded. A download reports unreadable
items in `failed`, with each item's name and problem type, and continues with the other items. A
rate limit ends the download with exit 0, `stopped` set to true and the untried names in
`remaining`; running the command again continues. Three network failures in a row, an expired
session or a file that cannot be written end it with that problem's exit code. Unknown media forms
are counted in `unknown` rather than treated as command failures; cached reads report `unknown` as
`null` because that count is not stored in the cache. `truncated` is true when the transcript
reports more messages or the 500-message search window is full.

`--limit` is 1 to 200 for `list` and 1 to 500 for `show` (default 20); anything else, and an `ID`
that is not 1 to 128 ASCII letters, digits, `_`, `.`, `:` or `-`, is refused before any
connection. `main` names the main chat, the conversation that `chat list` marks `primary`, and is
never sent as an id. `list` and `show` store what they read in the cache. `--cached` reads only
the cache and never touches the network; it cannot be combined with the `--transport` flag, and
exits 2 with `nothing cached yet; run musectl chat sync` before any read. `sync --from-beginning`
also marks cached messages that Muse no longer returns as removed; the stored position never moves
back, and stops before a message that is still being written. `sync --all` takes `--max-chats`
from 1 to 400 (default 100) and cannot be combined with an `ID` or `--from-beginning`; the
conversations beyond it are counted in `remaining`. It stores each conversation's title and time
as it syncs it, and skips a conversation whose listed time equals the time it had when `sync
--all` last synced it under the same `MUSECTL_HISTORY` setting; a `chat show` or `chat sync ID`
under another setting clears that mark, and a conversation listed without a time is synced on
every run. Conversations it never synced come first, then changed ones, then those whose last
attempt failed. A conversation whose read fails on its own (it no longer exists, its reply cannot
be read, Muse answers with an HTTP error, or the reply times out) while the connection still works
is counted in `failed` and the others still sync. A broken or closed connection, an expired
session, a 503 that outlasts the retries, or three network failures in a row stops the command: it
prints the counts so far with the problem (with `--json`, the counts and an `error` object) and
exits with that problem's code; the three conversations of such a streak are not counted in
`failed`. When Muse limits the requests, or the request budget runs out, part way, it keeps what
it saved, sets `stopped`, reports the conversations left in `remaining`, prints `Stopped early to
stay within the request limit; run the command again to continue.` and exits 0; running it again
starts with the conversations left. When the command stops before the conversation list is read,
`remaining` is `null` and it prints `Stopped before the chat list was read; run the command
again.`, followed by the problem unless Muse limited the requests. With `MUSECTL_HISTORY=off`
nothing is stored and `--cached` and `sync` are refused. Text from Muse is printed without
terminal control sequences.


```sh
musectl chat list --limit 10 --json
musectl chat show --limit 10
musectl chat sync --from-beginning
musectl chat sync --all --max-chats 50 --json
musectl chat send "What does Auto voice mean?" --chat new --json
musectl chat send --text-file question.txt
musectl chat delete CHAT_ID
```

### Deleting a side chat

`chat delete ID` deletes one side chat in Muse and then this profile's local copy. It cannot be undone.
Files made in the chat may be lost: save them first with `chat media ID`, which leaves out uploads. In one
live test, an image was still in the Muse Library 10 minutes after the deletion; what happens to videos,
uploads and other files is unknown. The main chat is refused. At a terminal the command shows the title and the last update and
asks. Without a terminal, and with `--json`, it needs `--yes`.

The deletion is sent at most once. No lock is held while the question is open; the command then takes the
generation lock and reads the chat list again. When the chat or the account changed meanwhile, it exits 2
and nothing is deleted. After the request, only the chat list decides:

| Result | Exit |
|---|---|
| The chat is no longer listed, Muse did not refuse, and the account and its main chat are the same | 0, `deleted` is `true` |
| Muse is still answering in the chat; it was not deleted | 11, [`busy`](problems.md#busy) |
| Anything else after the request | 44, [`write-unconfirmed`](problems.md#write-unconfirmed); the local copy is kept |

`local_copy` is `removed`, `none` (there was none) or `remains` (it could not be removed; running the
command again removes it). When Muse does not list the chat but a local copy exists, the command asks
whether to remove that copy, which may be the only one; `deleted` is then `false`. Without a copy it exits 2
with [`not-found`](problems.md#not-found).

The live deletions are recorded in [OKF-009](okf/009-side-chats.md#a-deletion).

Exit codes of the `chat` commands: 0; 2 (a wrong command line, or the transport is not available); 130 when
interrupted with Ctrl-C; the codes of a failed Muse connection are listed in [Error envelope reference](problems.md#exit-codes).

## `musectl search`

Finds cached messages that hold every word of `TEXT`, best match first, and prints each with the
matched words in square brackets. Without `--live` it reads only `cache.db`, which `musectl chat show` and
`musectl chat sync` fill; it does not touch the network, and no search spends quota. Every character of
`TEXT` is literal: quotes, `*`, `-`, `AND`, `NEAR` and `column:` act as plain words. A query made
only of punctuation matches nothing; punctuation-only words are ignored. Matching ignores case and
accents.

| Option | Does |
|---|---|
| `--chat ID\|main` | searches only one conversation; `main` is the main chat |
| `--limit N` | maximum matches, 1 to 200 (default 20) |
| `--live` | lets Muse search every chat instead of the cache; see below |
| `--json` | prints `hits` (`conversation_id`, `conversation_title`, `message_id`, `role`, `created_at`, `snippet`, `media_kinds`, `removed`) and `cached_chats` |

Text output is one line per match: conversation (`main` for the main chat), message id, role, time,
`(removed)` for a message Muse no longer returns, the snippet and the media kinds. No match prints
`No matches.` and exits 0; an empty cache prints `nothing cached yet; run musectl chat sync --all`.
`TEXT` of 1 to 200 characters after trimming, with no control characters other than tabs and line
breaks, a valid `--chat` and `--limit` are checked before the cache is opened. The first time a
cache from an earlier version is opened, any command builds the search index once. Where Python's
SQLite has no usable FTS5 module, `search` fails with
[`unexpected`](problems.md#unexpected) and every other command keeps working. With
`MUSECTL_HISTORY=redacted` no message text is stored, and syncing or showing a cached conversation
clears every stored message text of that conversation; with `MUSECTL_HISTORY=off`, `search`
without `--live` is refused.

With `--live`, `TEXT` is sent to Muse over the Noise transport, and Muse searches every chat, synced or
not. Muse decides what matches and in which order; its snippet carries no brackets from musectl. Nothing is
saved to the cache, `cached_chats` is left out, and `--chat` is refused. It is not offered over MCP.
A match in the main chat carries the id of that chat, not `main` or `null`. When as many matches as
`--limit` are printed, more may exist. Muse returned at most 100 when 200 were asked for.

```sh
musectl search "red fox" --live
musectl search "red fox" --chat main --limit 5
musectl search invoice --json
```

## `musectl feed`

`feed sync` makes one read request and stores Muse's recent Feed window in `cache.db`.
`feed show` reads the local copy without connecting and prints Markdown by default; `--json`
prints items with `id`, `kind`, `title`, `text`, `created_at`, `updated_at` and media `kind`
and basename. `--since DATE` filters by date in UTC; a value without a zone is treated as UTC,
and an aware value is converted to UTC. `--limit` accepts 1 to 200 (default 20), and
`--out-file FILE` writes output to a new file without replacing an existing file. With `--json`,
the file holds the `{"items": [...]}` object and standard output reports the file written. Feed media is not downloaded.
`feed sync --timezone ZONE` sends an IANA-shaped timezone name for server validation. The accepted
syntax is `UTC` or one to three slash-separated segments containing ASCII letters, digits, `_`, `+`
or `-`, with each segment no longer than 30 characters. The request carries `UTC` unless
`--timezone` is given.

```sh
musectl feed sync
musectl feed show --since 2026-01-01 --limit 20
```

## `musectl approvals`

`approvals list` prints the requests for which Muse waits for the user to allow or refuse something. It
answers none of them: answer in the Muse app or on muse.ai. The text output is one line per request: id,
expiry, title and question, the soonest expiry first. Without a request it prints
`Nothing is waiting for your approval.`, unless it left out a request whose status it does not know.

With `--json` it prints `{"approvals": [...], "left_out": N}`. A request has `id`, `title`, `question`, `why`,
`requested_at` and `expires_at`. `left_out` counts requests that Muse lists as waiting but that have expired, or
whose status musectl does not know; the text output names both. What Muse wants to send or do in detail is
not read.

```sh
musectl approvals list
musectl approvals list --json
```

HTTP status 501 is reported as [`not-found`](problems.md#not-found); the account may not have
approvals. That answer has not been observed. The other limits stated under
[`musectl goals`](#musectl-goals) apply. The names of the fields come from requests that were already approved
([OKF-016](okf/016-approvals.md)); no waiting request has been observed.

## `musectl goals`

`goals list` prints the goals that Muse keeps for the account, and `goals show ID` prints one of
them. With `--json`, `goals list` prints `{"goals": [...], "truncated": ...}` and `goals show` prints
one goal. A goal has `id`, `title`, `status`, `summary`, `description` and `last_activity_at`. The
updates and linked items of a goal are not printed. `truncated` is `true` when Muse has more goals
than the list, which the text output says as well; there is no option to read the rest.

```sh
musectl goals list
musectl goals show GOAL_ID --json
```

The `approvals`, `goals`, `tasks` and `connectors` commands run over the Noise transport only. All of them only read
and change nothing in Muse, except [`tasks pause` and `tasks resume`](#musectl-tasks). They print selected fields of the reply and store none of it on disk. The MCP
server does not offer them. A field that
Muse's reply does not hold, or holds in another type, is `null` with `--json` and `-` in the text. A
reply without its list, or with an entry without an id, ends as `protocol-changed`. An ID that is
empty, or that holds `/`, `..` or a control character, is refused with `invalid-input` before anything
is sent.

The names of the fields of goals, tasks and connectors were read from the live Muse service on 2026-12-29
([OKF-015](okf/015-account-reads.md)). Each of their commands that only reads was
run once against the live service on 2026-12-29, before an id that Muse does not accept ended as
`not-found`. The automated live tests of these commands passed on 2026-12-29.

## `musectl tasks`

`tasks list` prints the account's scheduled tasks. With `--json` it prints `{"tasks": [...]}`, where a
task has `id`, `title`, `mode`, `enabled`, `pausable`, `schedule_key`, `cadence`, `timezone` and
`next_run_at`. `cadence` has a `kind`, with `time` for the kind `daily` and `interval_seconds` for the
kind `interval`; the text shows `daily 09:00` or `every 3600 s`, and any other kind by its name alone.

`tasks runs` prints runs of the scheduled tasks, and can hold runs of a task that is no longer
listed. `--task ID` asks for the runs of one task, and
`--limit` accepts 1 to 100 (default 20). With `--json` it prints `{"runs": [...]}`, where a run has
`id`, `task_id`, `status`, `trigger_reason`, `scheduled_for`, `result_summary` and `error_text`.
`next_run_at` and `scheduled_for` are in UTC.

```sh
musectl tasks list
musectl tasks runs --task TASK_ID --limit 5 --json
```

`tasks pause ID` turns a scheduled task off in Muse, and `tasks resume ID` turns it on again. Both read
the task list first and ask for confirmation at a terminal, with the task's title in quotes on the line
above the question; `--yes` skips the question. With `--json`, or
without a terminal, a change without `--yes` is refused with `invalid-input` and no change is sent. A
task that is already in the wanted state is reported as `already on` or `already paused`: nothing is
asked and no change is sent. This is what Muse's list shows at that moment; whether the list can lag
behind a recent change is unknown. An
ID that is not in the list ends as `not-found`, and `pause` is refused with `invalid-input` for a task
that Muse marks as not pausable.

The change is sent at most once. musectl does not rely on Muse's reply to it: it reads the task list once
more, and only the wanted state there counts as success. Anything else ends as
[`write-unconfirmed`](problems.md#write-unconfirmed), because the change may have been applied;
`musectl tasks list` shows the state. An unconfirmed change may still take effect after a later
command reported `already on` or `already paused`. A connection that fails before the change is sent ends with its own
problem, such as `network`.

With `--json` they print `{"task": {...}, "changed": ...}`. `changed` is `true` when the command sent a
change and then read the wanted state back, and `false` when the task already had that state. The exit
code is 0 for both.

```sh
musectl tasks pause TASK_ID
musectl tasks resume TASK_ID --yes --json
```

One `tasks pause` and one `tasks resume` of the same task were run against the live Muse service on
2026-12-29. Both were confirmed by the task list ([OKF-015](okf/015-account-reads.md#changes)).

The limits stated under [`musectl goals`](#musectl-goals) apply.

## `musectl connectors`

`connectors list` prints the connectors that Muse lists for the account; `--connected` keeps those
whose `state` is `connected`, and ends as
[`protocol-changed`](problems.md#protocol-changed) when none is
`connected` and one has another `state` than `disconnected`, or none. With `--json` it prints `{"connectors": [...]}`, where a connector has
`id`, `name`, `state`, `needs_reauth`, `supports_multiple_accounts`, `is_custom`, `management_kind` and
`description`.

`connectors show ID` prints one connector and its `accounts`. The accounts are read, in a second
request, unless Muse says that the connector supports a single one; each has `id`, `name`, `connected` and
`needs_reauth`. `accounts` is `null` (`-` in the text) when the connector supports a single
account, and `[]` (`none`) when the list is empty. When the request for the accounts
fails with a network or server error or with status 404, or its reply has an unexpected form, the connector is still
shown, the text says `accounts: could not be read`, and `accounts` is `null` with
`accounts_unreadable` set to `true`. A missing sign-in, a busy service or a rate limit
ends the command.

```sh
musectl connectors list --connected
musectl connectors show CONNECTOR_ID --json
```

The limits stated under [`musectl goals`](#musectl-goals) apply.

## `musectl credits`

Shows plan usage and the additional-token balance. It sends no prompt.

| Flag | Meaning |
|---|---|
| `--json` | Print JSON |

```sh
musectl credits
musectl credits --json
```

Text output:

```text
Plan:              <plan name>
Weekly usage:      <n>% used (<quota status>)
Resets:            YYYY-MM-DD HH:MM UTC
Additional tokens: <Muse's label, or none>
```

`--json` fields (this object has no `status` member): `plan`, `percent_used`, `resets_at`
(ISO 8601), `quota_status`, `topup_label`, `topup_balance`, `topup_total`. The last three can
be `null`.

Exit codes: 0; 3; 24; 42; 43.

## `musectl settings show`

Shows the settings of the Muse account, as the Settings dialog of muse.ai holds them. These are
not the settings of `musectl` itself, which [`musectl config`](#musectl-config) manages. The
command opens the dialog and its sections and reads them. It changes nothing, sends no prompt,
spends no quota and takes no generation lock.

| Flag | Meaning |
|---|---|
| `--json` | Print JSON |

```sh
musectl settings show
musectl settings show --json
```

`--json` fields (this object has no `status` member):

| Field | Holds |
|---|---|
| `theme` | the theme colour |
| `browser` | `other_devices`, `visit_websites`, `saved_credentials`, `download_files`, `upload_files`, `background_sync`, each in the words of the page, for example `Custom, Allow` |
| `connectors_permission`, `web_access_permission` | `auto_allow` or `always_ask` |
| `improve_models`, `live_avatar` | `true` or `false` |
| `voice` | the name of the voice of Muse in calls |
| `unread` | the names of the values that are `null`, for example `theme` or `browser.visit_websites` |

The text output prints one line for each value, with `unread` for a `null` one and `on` or `off`
for a switch.

Only the English page has been observed. A value that is missing or not recognised is reported
as unread and the command succeeds. When no value can be read, for example because the section
names are in another language, it ends as `page-changed`. The mode (light, dark or system) is
not printed: each browser keeps its own, and the account does not hold it. Devices,
connected apps, e-mail addresses, phone numbers and plan data are not printed.

Exit codes: 0; 2; 3; 24; 42; 43.

## `musectl settings set`

Changes one setting of the Muse account and reads it back in a new browser before it reports
success. It sends no prompt, spends no quota and takes no generation lock.

| Argument or flag | Meaning |
|---|---|
| `NAME` | The setting, from the table below |
| `VALUE` | The new value; upper and lower case are the same, except in a voice name |
| `--json` | Print JSON: `name`, `old`, `new` and `changed` |

| `NAME` | `VALUE` |
|---|---|
| `theme` | `Match my avatar`, `Default`, `Blue`, `Purple`, `Pink`, `Orange`, `Green`, `Beige`, `Monochrome` |
| `live_avatar` | `on`, `off` |
| `connectors_permission`, `web_access_permission` | `auto_allow`, `always_ask` |
| `browser.upload_files` | `Ask`, `Deny` |
| `voice` | A name exactly as [`musectl voice list`](#musectl-voice-list) prints it |

```sh
musectl settings set theme Blue
musectl settings set voice "Aria"
musectl settings set browser.upload_files Deny
musectl settings set live_avatar off --json
```

`voice` is the voice of Muse in calls. A name that the voice picker of Muse does not show ends as
`invalid-input`, exit 2, and nothing is changed. After a change of `browser.upload_files`, Muse marks
the permission as `Custom`, also when the old value is set again; `settings show` prints that mark,
for example `Custom, Ask`. The menu of the permission has no entry that removes the mark.

`auto_allow` lets Muse act without asking for some actions; `always_ask` makes it ask each time.
When the setting already has the value, nothing is clicked and `changed` is `false`. When the
present value cannot be read, nothing is changed and the command ends as `page-changed`. When a
new browser does not show the new value in two reads, it ends as `write-unconfirmed`: the change may have
been made, the command does not click again, and `musectl settings show` tells which value holds.

The other permissions of the cloud browser, the model improvement switch, the plan and its
payment, connectors, resets, approvals, devices and sign-out of Muse cannot be changed from the
command line.

Exit codes: 0; 2; 3; 24; 42; 43; 44.

## `musectl voice tts`

Turns text into speech and saves an MP3.

| Flag or argument | Meaning |
|---|---|
| `TEXT` | The words to speak. Give exactly one of `TEXT` or `--text-file` |
| `--text-file FILE` | Read the words from a UTF-8 file, or from standard input with `-`; see [Text from a file or a pipe](#text-from-a-file-or-a-pipe) |
| `--voice NAME` | One voice for the whole text: a name from `musectl voice list` or a [custom voice](#musectl-voice-custom-create) |
| `--speaker Name=Voice` | Repeat for two or more speakers; `Voice` can be a [custom voice](#musectl-voice-custom-create). Cannot be combined with `--voice` |
| `--out-file FILE` | Exact output file (`.mp3`) |
| `--out-dir DIR` | Output folder |
| `--json` | Print JSON |
| `--timings` | Also write the word timings beside the audio; see [Word timings](#word-timings) |
| `--chat CHAT` | `main` (default), `new` for a new side chat, or a conversation id; see [Chats](#chats) |
| `--repeat` | Send even if a recent run for the same media and prompt had an uncertain outcome |

```sh
musectl voice tts "The harbour lights came on one after another." --voice Helio --out-file lights.mp3
musectl voice tts --text-file script.txt --speaker "Marcus=Helio" --speaker "Elena=Calming Shawl"
```

With several speakers every non-blank line of the script is `Name: words`, each name has a
`--speaker`, the names are distinct, and every declared speaker has a line.

The script is checked before anything is sent. It is refused if it:

- is empty or longer than 4000 characters;
- contains digits, `%` or a currency symbol (write them out in words);
- contains a link, an email address, an HTML entity or emoji;
- contains brackets or tags such as `[whispers]`, or markdown;
- contains consecutive words in capitals;
- contains speaker labels such as `Lan:` in a single-voice clip.

**Output:** the saved path. `--json` fields: `status`, `path`, `bytes`, `format`,
`elapsed_seconds`.

### Text from a file or a pipe

`musectl voice tts` and `musectl chat send` take `--text-file FILE` instead of `TEXT`.
`--text-file -` reads standard input; `--text-file ./-` reads a file with that name. The text is
UTF-8. A byte order mark and the spaces and blank lines around the text are dropped, and every
line end becomes a line feed, so the checks, the duplicate guard and the history see the same text as a typed one. No
text, two texts, a `TEXT` that is only `-`, a file that cannot be read, text that is not UTF-8 or
holds a NUL character, and `--text-file -` while standard input is a terminal, closed or missing are refused with [`invalid-input`](problems.md#invalid-input)
(exit 2) before anything is sent. Windows PowerShell 5.1 pipes text as ASCII by default, which
turns other characters into `?`: give a file name there, or set `$OutputEncoding` to UTF-8 first.
On Windows, a command that waits for piped text stops only when the pipe closes; nothing is sent.

```sh
cat question.txt | musectl chat send --text-file -
cat script.txt | musectl voice tts --text-file - --voice Helio --out-file lights.mp3
```

### Word timings

`--timings` writes `<audio file name>.words.json` beside the audio: `lights.mp3` gives
`lights.mp3.words.json`. With `--json` the result also has `timings_path`.

```sh
musectl voice tts "The harbour lights came on." --voice Helio --out-file lights.mp3 --timings
```

It needs the optional extra `musectl[timings]` (faster-whisper) and the model that
`musectl voice timings-model` downloads. Both are checked before anything is sent: without them,
or when the sidecar already exists for `--out-file`, the run is refused and no quota is spent.

The file has the format `words/1`
([schema](https://github.com/ffroliva/musectl/blob/main/schemas/words-1.schema.json)):

```json
{"schema":"words/1","audio":{"file":"lights.mp3","duration_ms":1400,"sha256":"<64 hex digits>"},
 "language":"en","provider":"muse","source":"aligned",
 "words":[{"text":"The","start_ms":0,"end_ms":180}]}
```

`text` is the word of the script with its punctuation, not what the recogniser heard. Punctuation
between two words belongs to the first. In a dialogue each word also has `speaker`. `language` is
the one the recogniser reports. Times are whole milliseconds, and `start_ms` never decreases.

A script word that was not recognised gets a time interpolated between its neighbours. If fewer
than half of the script's words are recognised, the run ends with
[`timings-unmatched`](problems.md#timings-unmatched). Languages written without spaces between
words, such as Chinese or Japanese, are not supported: a whole sentence is one token and does not
match. If the timings fail after the audio is saved, the audio stays, the problem names it, the
generation record remains `ok` and the prompt is not sent again.

On 18 s of synthetic English speech with known word times (38 words, Windows, 2026-12-23), the start
of a word was off by 88 ms at the median and by 294 ms at most.

On two recordings made by Muse (22 words, one of them a dialogue of two speakers, Windows,
2026-12-23), every word of the script was matched, and each word of the dialogue had the right
speaker. After the two pauses of the dialogue, the word started 25 ms and 37 ms before the sound. The
error of the other words is unknown, because Muse gives no word times to compare with.

**Exit codes:** 0; 2; 3; 11; 24; 42; 43; 44; 47.

## `musectl voice timings-model`

Downloads the pinned multilingual faster-whisper model, about 148 MB from `huggingface.co`, into
the musectl home. Every file is checked against its pinned size and SHA-256. Before the download
one line on standard error gives the size and the source; `--json` leaves it out. When the model
is already there and valid, nothing is downloaded. Generation never downloads the model.

| Flag | Meaning |
|---|---|
| `--json` | Print JSON: `status` and `path` |

```sh
musectl voice timings-model
```

**Exit codes:** 0; 2; 42.

## `musectl voice list`

Lists Muse's voices. The first run reads the catalog from Muse over the Noise transport and
saves it as `voices.json` in the home folder; later runs read that file and send nothing.
`--refresh` reads the catalog again and reports the voices added, removed and changed since
the saved copy. Spends no quota.

| Flag | Meaning |
|---|---|
| `--refresh` | Read the catalog from Muse again and report what changed |
| `--gender G` | `M`, `F` or `N`, or the whole word (`masculine`, `feminine`, `neutral`) |
| `--accent A` | Part of the accent, ignoring case; Muse writes accents as a language and region, such as `English (UK)`, so `UK` matches; `Southern` matches the Southern US accent |
| `--tone T` | Part of the tone, ignoring case, for example `Warm` or `Calm` |
| `--search WORDS` | Every word must be in the voice's name or description |
| `--limit N` | Most voices to print, 1 to 5000 (default 50) |
| `--json` | Print JSON |

```sh
musectl voice list --gender F --accent UK
musectl voice list --search "calm narrator" --limit 10
musectl voice list --refresh
```

A voice's name goes to `voice tts --voice` or `--speaker Name=Voice`. Filters are checked
before anything is read, and `--refresh` refuses `--transport browser`.

**Output:** the catalog size and reading time, then one line per voice: name, gender, accent,
tone and id; after `--refresh`, the counts and names of the added (`+`), removed (`-`) and
changed (`~`) voices. `--json` fields: `voices` (each with `id`, `name`, `gender`, `accent`,
`tone`, `description`), `matched`, `catalog`, `fetched_at`, `refreshed`, and `changes` (`added`,
`removed`, `changed`, or `null` when there was no saved copy to compare), and `saved` (`false`
when the home folder could not be written; the list is still printed, and the next run reads
Muse again). An empty catalog reply is refused as `protocol-changed` and is never saved.

**Exit codes:** 0; 2; 3; 42; 43.

## `musectl voice custom create`

Names a Muse voice with a speed and a style. `voice tts --voice NAME`, `--speaker Label=NAME` and
the MCP speech tool then use it by that name. The command sends nothing and spends no quota.

| Flag or argument | Meaning |
|---|---|
| `NAME` | The new name: 1 to 50 letters, digits, spaces or `_ . ' -`; compared without case. The name of a Muse voice is refused |
| `--voice BASE` | The Muse voice, written exactly as `musectl voice list` prints it; another custom voice is refused |
| `--speed N` | 1 to 200 (default 100, the normal speed) |
| `--style TEXT` | How the voice speaks: 1 to 200 letters, digits, spaces or `, . ' -` on one line |
| `--replace` | Overwrite the custom voice that has this name |
| `--json` | Print JSON |

```sh
musectl voice custom create Marcus --voice Helio --speed 70 --style "deep, calm, unhurried"
musectl voice tts "The harbour lights came on one after another." --voice Marcus --out-file lights.mp3
```

`BASE` is checked against the local voice list, so `musectl voice list` must have run once. The
voices are kept in `custom-voices.json` in the home folder and shared by every profile. A file that
cannot be read is refused by these commands and by every `voice tts`, and is never overwritten.
If a later voice list holds a voice with the name of a custom voice, the custom voice is used.

How a custom voice is used:

- Without a style, the prompt is the usual one with the voice's speed.
- One voice with a style is sent as a dialogue of one speaker, `Narrator`: each line that is not
  blank gets this label. The labels count toward the 4000 characters, and a line without words is
  refused. The word timings do not contain the label.
- In a dialogue, each speaker with a style gets a description. Muse takes one speed per run, so
  speakers whose voices have different speeds are refused; a Muse voice counts as 100.

Muse follows the speed: the same sentence took 5.70 s at speed 100 and 8.18 s at speed 70 (one clip
each, 2026-12-23). A style changed the delivery in the clips measured, and a speed of 80 together
with a style followed both (one clip, 2026-12-24). What a given style text does is unknown, as are
other speeds and styles in a dialogue. See [OKF-003](okf/003-emotion-and-delivery-control.md).

**Output:** the custom voice. `--json` fields: `status`, `name`, `voice`, `speed`, `style`.

**Exit codes:** 0; 2.

## `musectl voice custom list`

Lists the custom voices in name order, with the Muse voice, speed and style of each. Sends nothing.

```sh
musectl voice custom list
```

**Output:** one line per voice. `--json` field: `voices` (each with `name`, `voice`, `speed`,
`style`).

**Exit codes:** 0; 2.

## `musectl voice custom delete`

Deletes the custom voice `NAME`, compared without case. An unknown name is refused. Sends nothing.

```sh
musectl voice custom delete Marcus
```

**Output:** the deleted name. `--json` fields: `status`, `name`.

**Exit codes:** 0; 2.

## `musectl image t2i`

Generates an image from a prompt. The file is saved with the suffix for its detected format.

| Flag or argument | Meaning |
|---|---|
| `PROMPT` | What to draw |
| `--aspect` | `16:9`, `9:16` or `1:1`. Without it, Muse chooses |
| `--out DIR` | Output folder |
| `--out-dir DIR` | Output folder; alias of `--out` |
| `--out-file FILE` | Output file; the suffix is changed to match the detected format |
| `--json` | Print JSON |
| `--chat CHAT` | `main` (default), `new` for a new side chat, or a conversation id; see [Chats](#chats) |
| `--repeat` | Send even if a recent run for the same media and prompt had an uncertain outcome |

```sh
musectl image t2i "A stone bridge over a quiet river at dawn" --aspect 16:9
musectl image t2i "A paper boat on still water" --aspect 1:1 --out pictures --json
```

**Output:** the saved path. `--json` fields: `status`, `path`, `bytes`, `format`, `width`,
`height`, `duration_seconds`, `elapsed_seconds`.

**Exit codes:** 0; 2; 3; 11; 24; 42; 43; 44; 47.

If Muse returns a format different from the requested suffix, the file is saved under the
suffix of its detected format and exit 43 names the saved file.

## `musectl image i2i`

Makes a new image from one or more reference images.

| Flag or argument | Meaning |
|---|---|
| `PROMPT` | What to change or make |
| `--ref FILE` | A PNG, JPEG or WebP image; required, repeatable |
| `--aspect` | `16:9`, `9:16` or `1:1` |
| `--out DIR` | Output folder |
| `--out-dir DIR` | Output folder; alias of `--out` |
| `--out-file FILE` | Exact output file (`.webp`) |
| `--json` | Print JSON |
| `--chat CHAT` | `main` (default), `new` for a new side chat, or a conversation id; see [Chats](#chats) |
| `--repeat` | Send even if a recent run for the same media and prompt had an uncertain outcome |

```sh
musectl image i2i "Make it a bright summer noon" --ref photo.png --aspect 9:16
musectl image i2i "Put the flag on the lighthouse" --ref lighthouse.png --ref flag.png
```

**Output and exit codes:** as for `image t2i`. An input that cannot be read or is not an
image exits 2.

## `musectl video t2v`

The browser is the default. [Text to video over Noise](#generating-without-a-browser)
requires enabled history and has no live verification.

Generates a video from a prompt and saves an MP4 with sound. There is no flag for duration,
model or count. Without a length in the prompt, clips are usually 10 seconds long. A length in
seconds written in the prompt has been followed, from 4 to 30 seconds; a shorter
request was met by cutting a 4 second clip ([OKF-008](okf/008-image-and-video-results.md)).

| Flag or argument | Meaning |
|---|---|
| `PROMPT` | What happens in the clip |
| `--aspect` | `16:9` or `9:16` |
| `--out-dir DIR` | Output folder |
| `--out-file FILE` | Exact output file (`.mp4`) |
| `--json` | Print JSON |
| `--chat CHAT` | `main` (default), `new` for a new side chat, or a conversation id; see [Chats](#chats) |
| `--repeat` | Send even if a recent run for the same media and prompt had an uncertain outcome |

```sh
musectl video t2v "Waves rolling onto a pebble beach" --aspect 16:9
```

**Output:** the saved path. `--json` fields: `status`, `path`, `bytes`, `format`, `width`,
`height`, `duration_seconds`, `elapsed_seconds`.

**Exit codes:** 0; 2; 3; 11; 24; 42; 43; 44; 47.

## `musectl video i2v`

Animates an image, using it as the first frame. There is no `--aspect`: the clip takes the
shape of the source picture.

| Flag or argument | Meaning |
|---|---|
| `IMAGE` | The first frame (PNG, JPEG or WebP) |
| `PROMPT` | Optional description of the motion |
| `--initial-frame FILE` | The first frame as a flag; the only positional argument is then the prompt |
| `--out-dir DIR` | Output folder |
| `--out-file FILE` | Exact output file (`.mp4`) |
| `--json` | Print JSON |
| `--chat CHAT` | `main` (default), `new` for a new side chat, or a conversation id; see [Chats](#chats) |
| `--repeat` | Send even if a recent run for the same media and prompt had an uncertain outcome |

```sh
musectl video i2v photo.png "The camera slowly pushes in"
musectl video i2v "Gentle waves" --initial-frame photo.png
```

**Output and exit codes:** as for `video t2v`.

## `musectl video r2v`

Generates a video that uses images as references, not as the first frame.

| Flag or argument | Meaning |
|---|---|
| `PROMPT` | What happens in the clip |
| `--ref FILE` | A PNG, JPEG or WebP image; required, repeatable |
| `--aspect` | `16:9` or `9:16` |
| `--out-dir DIR` | Output folder |
| `--out-file FILE` | Exact output file (`.mp4`) |
| `--json` | Print JSON |
| `--chat CHAT` | `main` (default), `new` for a new side chat, or a conversation id; see [Chats](#chats) |
| `--repeat` | Send even if a recent run for the same media and prompt had an uncertain outcome |

```sh
musectl video r2v "The lighthouse at night" --ref lighthouse.png --ref flag.png
```

**Output and exit codes:** as for `video t2v`.

## `musectl demo`

Saves a result that Muse made earlier and that ships with `musectl`: a voice clip, an image or a video.
It needs no account, network or browser, and spends no quota.

```sh
musectl demo image
musectl demo voice --out-file sample.mp3
musectl demo video --out-dir samples --json
```

| Option | Meaning |
|---|---|
| `voice`, `image` or `video` | the media to save |
| `--out-dir DIR` | directory to save in (default: the current one) |
| `--out-file FILE` | exact file to write; an existing file is never overwritten |

**Output:** the path, and the command that generated the sample. With `--json`: `status`, `path`,
`bytes` and `format` as a generation reports them, `width`, `height` and `duration_seconds` for an
image or a video, `"sample": true`, `command` and `reduced`. The image and the video are smaller
copies of what Muse returned (`"reduced": true`), so their size and dimensions are not those of a
generation. A sample has no `elapsed_seconds`, `chat` or
`record`, because nothing was generated, and it does not enter the history.

**Exit codes:** 0; 2 when the target cannot be written.

## `musectl docs`

Prints these pages. They ship inside the package, so the command works offline. The long name
`musectl documentation` does the same.

| Flag or argument | Meaning |
|---|---|
| none | List the topics |
| `TOPIC` | Print a page. The topic is the file name in `docs/` or `docs/reference/`, lower case with `_` as `-`; a unique prefix works. A problem type, such as `busy`, prints its entry in `problems` |
| `--search TERM` | Print matching lines as `docs/FILE.md:LINE` |
| `--json` | Print JSON, for all three forms |

```sh
musectl docs
musectl docs usage
musectl docs --search lock
musectl docs authentication --json
```

**Output:** the list, the page, or at most 20 matching lines. With `--json`: `status` and, for the
list, `topics` (each with `topic`, `file`, `summary`); for a page, `topic`, `file`, `content`; for a
search, `matches` (each with `file`, `line`, `text`) and `total`.

**Exit codes:** 0; 2 for an unknown or ambiguous topic, an empty search term, or a topic together
with `--search`.

## `musectl history`

History commands work offline. `history list` prints the latest 20 runs by default; `--limit N`
sets the maximum, `--failed` selects failed and interrupted runs, and `--json` prints records as JSON. Records
include prompts when `MUSECTL_HISTORY=store`; redacted mode omits prompt text.

```sh
musectl history list
musectl history list --failed --limit 5 --json
musectl history show 12 --json
musectl history clear --yes
```

### The generation record

`history show ID` prints the full record of one run. A generation command prints the same object as
`record` with `--json`, after a success and after a failure of a run that had started. Its form,
`generation-record/1`, is defined by the JSON Schema
[`schemas/generation-record-1.schema.json`](https://github.com/ffroliva/musectl/blob/main/schemas/generation-record-1.schema.json),
which other tools can share.

| Field | Content |
|---|---|
| `tool`, `operation`, `status` | the musectl version, `t2i`, `i2i`, `t2v`, `i2v`, `r2v` or `tts`, and `ok`, `failed`, `refused` or `interrupted` |
| `started_at`, `finished_at` | UTC, ISO 8601 |
| `prompt` | the prompt as given to the command; musectl may add words such as the aspect ratio when it sends it |
| `model` | always `{"name": null, "reported": false}`: no reply of muse.ai names a model |
| `options` | what was asked for: `aspect`, and for speech `voice`, `speed`, `style`, `custom_voice` (the custom name, or `null`) and `speakers`; `repeat` is `true` when the run was sent with `--repeat` or `repeat: true`, and absent otherwise; `resolution`, `duration_s`, `seed` and `count` are `null`, because musectl cannot set them |
| `references` | each input file in order: name without folder, SHA-256 and size |
| `ids` | `run`, the history id, and `conversation`, the side chat's id; `null` for the main chat, whose id the page does not show, and for a new side chat whose id was not yet known when the run ended |
| `result` | the saved file: path, SHA-256, size, format, dimensions and duration; `null` without a file |
| `spend` | the weekly quota percentage before and after with `--cost`, and `charged`: `no` when nothing was sent, `yes` when the percentage rose, otherwise `maybe` |
| `problem` | the problem type and detail when `status` is not `ok` |

A field that musectl cannot know is `null`. `status` is `refused` when a limit is reached
(`quota-exhausted`); a prompt that Muse declines in its own words is `failed`. Runs of versions
before 0.4.0 show `null` for what those versions did not store. A command that is interrupted or
ends as `unexpected` prints no record; `history show` has it. The hash of a reference is taken just
before the run starts, so a file that changes during the run can differ from what was sent. With `MUSECTL_HISTORY=off`, `ids.run` is `null`; with `redacted`,
`history show` returns `prompt` and `problem.detail` as `null`.

`history clear` requires `--yes`; without it the command exits with code 2. `auth logout` deletes
the profile with its generation history, and asks first unless `--yes` is given.

## `musectl mcp`

`mcp run` serves the read-only commands and three generation tools (speech, image, video) to an
MCP client over stdin and stdout, until the client closes stdin. `--no-spend`, or a
`MUSECTL_MCP_SPEND` that is not `true`, `1` or `yes` (unset included), or `MUSECTL_NO_SPEND` switched on, offers no tool that spends quota, `--root DIR` names the
folder for the tools' files (default `musectl-output` under the working directory, not created at
start), and `--max-generations N` sets the per-process limit for tools that generate media (at
least 1, default 10). `MUSECTL_MAX_GENERATIONS` limits the tools and the command line together. `--json`
applies to a failure before the server starts. The tools and their results are in
[MCP server](MCP.md).
`--no-content-reads` removes the tools that read chats, Feed, library and files; see
[Returned content](MCP.md#returned-content).

```sh
musectl mcp run --no-spend
```

**Exit codes:** 0 when the client closes stdin; 2 for a `--max-generations` below 1 or an invalid limit in
the settings.

`mcp setup --target claude-desktop|codex` adds the server entry `uvx musectl mcp run` to the
client's configuration file; for Claude Desktop the entry adds an absolute `--root` under the
home folder's `Documents`. It merges into the file, leaves an existing `musectl` entry
untouched, keeps one backup of the original and refuses a file it cannot parse. The details are
in [MCP server](MCP.md#add-the-server-to-a-client).

```sh
musectl mcp setup --target codex --json
```

**Exit codes:** 0 when the entry is added or already present; 2 for a configuration file that
cannot be read, parsed or written.

## `musectl update`

Upgrades a copy installed with `uv tool install musectl` through `uv tool upgrade`, then downloads
the Chromium build that the new version needs. It contacts PyPI, or the index `uv` is set to use, and
Playwright's download server, sends nothing to muse.ai and needs no sign-in. `musectl` never looks for a new version by itself.

Any other copy (pip, a checkout, a wheel file) is refused with exit 2 and is updated the way it was
installed. A version pinned at install time, such as `musectl==0.5.0`, stays pinned; the output then names
the `uv tool install` command that installs the newest stable release. Close other running `musectl` processes
first, MCP servers included. On Windows a copy in use is refused with exit 2 before anything is changed, `uvx musectl update` included; macOS and Linux do not check.

```sh
musectl update
musectl update --json
```

**Output:** the versions before and after; the progress of both tools goes to stderr. On Windows that
progress can hold `uv`'s error about the running `musectl.exe` although the update succeeds; the exit
code decides. With `--json`: `status`, `from`, `to`, `updated` and `unpin`, the command that installs the
newest stable release over a copy that is pinned or limited to a version, otherwise `null`. The command repeats the
packages added with `--with` and no other choice of the install, such as an index, a constraint or a
`UV_TOOL_DIR`. It is also `null` for a copy with a package added from Git or a folder.

**Exit codes:** 0, also when nothing newer was installed; 1 (`update-failed`); 2 for a copy that `uv`
does not manage or, on Windows, that is in use; 24 when Chromium could not be downloaded.

## `musectl telemetry`

Manages the weekly usage counters stored in `telemetry.db` in the home folder and their weekly
upload, which is off until `musectl telemetry on`; see [Privacy](PRIVACY.md#weekly-upload). All four subcommands run offline,
take no lock and are not counted themselves.

| Command | Does | Flags |
|---|---|---|
| `musectl telemetry status` | Show whether local telemetry is enabled, why, the database path, weeks stored, and whether the weekly upload is on and why | `--json` |
| `musectl telemetry show` | Print counters grouped by ISO week and metric (default: latest 4 weeks), then the exact JSON of the next report to upload, or why none will be sent | `--weeks N`, `--json` |
| `musectl telemetry on` | Remove the `telemetry.off` sentinel file (does not override `MUSECTL_TELEMETRY` or `DO_NOT_TRACK`) record consent to the weekly upload, and print what is sent | `--json` |
| `musectl telemetry off` | Create `telemetry.off` to disable local counting and the upload, and delete any upload consent; `--delete` also removes `telemetry.db` and its `-wal`/`-shm` files | `--delete`, `--json` |

```sh
musectl telemetry status
musectl telemetry status --json
musectl telemetry show --weeks 4
musectl telemetry off --delete
musectl telemetry on
```

**Exit codes:** 0 on success; 2 for `--weeks` below 1 or an unreadable database or opt-out file.

## `musectl config`

Reads and changes the settings kept in the `.env` files that musectl loads; see
[Configuration](CONFIGURATION.md#env-files) for the keys, the files and the precedence (flag, then
environment variable, then `./.env` ([with limits](CONFIGURATION.md#env-files)), then `<home>/.env`, then the built-in default). All
subcommands run offline and take no lock. Keys are the environment variable names and are matched
without regard to case. The origins are `env`, `./.env` (`env-file` when `--env-file` or `MUSECTL_ENV_FILE` names the file), `<home>/.env` and `default`.

| Command | Does | Flags |
|---|---|---|
| `musectl config list` | Print the settings that are set, then unknown `MUSECTL_*` keys by file, then a count line | `--show-origin`, `--all` (also keys at their default), `--json` |
| `musectl config get KEY` | Print the value in use alone on standard output; exit 1, printing nothing, when no value applies | `--show-origin`, `--json` (always exit 0, `effective` is `null` when none applies) |
| `musectl config set KEY [VALUE]` | Validate and store a setting in `<home>/.env`; without `VALUE`, read it from a terminal prompt | `--local` (write `./.env`, or the `--env-file` file), `--stdin`, `--json` |
| `musectl config unset KEY` | Remove a key from `<home>/.env` | `--local`, `--json` |
| `musectl config path` | Print the file `config set` writes | `--local` (the `./.env` or `--env-file` file), `--json` |

`config set` refuses an unknown key (with a "did you mean" hint), a value that is not allowed,
a value containing CR, LF or NUL or a `${NAME}` reference, `MUSECTL_TELEMETRY` (use
`musectl telemetry on` or `off`), `MUSECTL_MCP_SPEND` (environment only) and `MUSECTL_HOME`,
unless `--local` writes a file named with `--env-file` or `MUSECTL_ENV_FILE`. A value that starts with `-` is given after `--`. When a higher-precedence
source still overrides the written value, it prints `warning: ...` on standard error.

```sh
musectl config set MUSECTL_TRANSPORT noise
musectl config get MUSECTL_TRANSPORT --show-origin
musectl config list --all
musectl config set MUSECTL_HISTORY off --local
musectl config unset MUSECTL_HISTORY --local
musectl config path
```

**Exit codes:** 0 on success; 1 for `get` when no value applies; 2 for a refusal or an unreadable
`.env` file.

## Timeouts

| Stage | Limit |
|---|---|
| Page, chat history or Settings to load | 20 s |
| Sections of Settings, for each read by the `settings` commands | 30 s |
| Sent prompt to appear in the chat | 30 s |
| Attachments to upload | 120 s |
| Answer over the Noise transport, complete | 60 s, plus 1 s for each 32 KiB received |
| Each part of a file download over the Noise transport | 60 s |
| Speech result | 900 s |
| Image result | 600 s |
| Video result | 1200 s |
| Text-only reply, unchanged, taken as final | 30 s (speech), 180 s (image, video) |

Measured run times are in [Live verification](LIVE_VERIFICATION_v0.2.0.md).

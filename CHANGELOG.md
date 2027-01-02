# Changelog

All notable changes to `musectl` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `install.sh` (macOS, Linux) and `install.ps1` (Windows), served from the documentation site, install or
  repair `musectl` and its Chromium in one command, and `uv` when it is missing.
- `chat delete ID` deletes one side chat in Muse and its local copy after a confirmation (`--yes` without a
  terminal). It sends one request and trusts only the chat list read afterwards. In a live test, an
  image made in the chat stayed in the Muse Library.
- `approvals list` shows the requests that wait for the user's approval in Muse. It answers none of them.
- The README shows a star history chart and badges for downloads, the quality gate, coverage and Glama.
- The package metadata lists Python 3.13 and 3.14 beside 3.12.
- Short READMEs in [Brazilian Portuguese](README.pt-BR.md) and [Simplified Chinese](README.zh-CN.md).
- `voice tts` and `image t2i` take `--transport noise` for prompt submission and file download.
  Attached pictures, `--chat new` and `--cost` still need the browser.
- `video t2v` accepts `--transport noise` for text prompts with a saved sign-in and enabled
  history. It checks MP4 structure before saving. A video listed only as an attachment or marked missing
  does not confirm a generated clip. A finished image from an earlier prompt in the chat does not
  block the command. The browser remains the default. Live video generation
  over Noise is unverified.
- `search --live` lets Muse search every chat, including chats that were never synced. It saves nothing.
- `chat send` takes `--text-file FILE` instead of `TEXT`, and `--text-file -` reads standard input for
  `chat send` and `voice tts`. A byte order mark and the spaces and blank lines around the
  text are not part of it.
- `goals list|show`, `tasks list|runs` and `connectors list|show` read the account's goals, scheduled tasks and connectors over the Noise transport. They change nothing. The field names were read from the live service on 2026-12-29; the automated live tests of the six commands passed that day.
- `tasks pause` and `tasks resume` turn a scheduled task off and on over the Noise transport, after a confirmation or with `--yes`. The change is sent at most once, and only the state read back from the task list counts as success. One pause and one resume of a real task were confirmed on 2026-12-29.

### Changed

- Speech and images with `--transport noise` or `MUSECTL_TRANSPORT=noise` never open Chromium, like
  `video t2v`. They refuse `--cost` and need a readable history (`MUSECTL_HISTORY=store` or `redacted`); with
  `off`, use the browser transport, which stays the default. A recorded `quota-exhausted` of any media kind
  blocks speech, images and video over Noise, each until a later success of that kind with the
  browser in the same profile. A limit recorded before the upgrade counts, even if another kind has
  succeeded since.
- The advice of `interrupted` and `write-unconfirmed` also covers a change to a scheduled task.
- The MCP server uses `mcp` 2.4 (`mcp>=2.4,<2.5`).
- The README, its translations, `llms.txt`, the Recipes page and the home page describe how a script or a
  coding agent asks Muse a question with `chat send`. The README names every command group and marks those
  that are not in 0.5.0.
- `voice tts` refuses a `TEXT` that is only `-`, and a text with a NUL character, with `invalid-input`.
- The spaces and blank lines around the text of a `voice tts --text-file` file are no longer part of it,
  so a run that an earlier version recorded with that file is not recognised as a repeat.
- On Windows, a program that decodes the piped plain output of `musectl` with the system code page reads
  accents wrong, because that output is now UTF-8. `--json` output is ASCII only, and
  `PYTHONIOENCODING` restores another encoding.

### Fixed

- A browser generation that ends with [`capture-failed`](docs/problems.md#capture-failed)
  prints a manual listing command on terminal stderr. JSON, piped errors and MCP stay
  unchanged. The listing uses Noise and can update the local transcript cache.
- A Noise connection that Muse refuses with HTTP status 502, 503 or 504 is tried again, at most three
  attempts in all, before any request is sent; a refused connection names its HTTP status.
- The warning that `auth status` prints when it turns to the browser includes the problem detail.
- An answer over the Noise transport that arrives in small parts can no longer hold a command without
  end: it must be complete within 60 seconds, plus one second for each 32 KiB received. File downloads keep the limit for each part.
- On Windows, output that goes to a file or a pipe is UTF-8 instead of the legacy code page, which
  turned emoji into `?`. `PYTHONIOENCODING` and `PYTHONUTF8` still decide when they are set.
- `musectl mcp run` serves a client that opens with `initialize` and then names its protocol version on
  each request, as Claude Desktop does. Every tool call of such a client was refused with "this connection
  serves the handshake protocol era".
- On Windows, `mcp setup --target claude-desktop` writes to the settings folder of the newer Microsoft Store
  builds of Claude Desktop when one is installed. Those builds do not read `%APPDATA%\Claude`.
- `musectl update` no longer calls a pinned copy, such as `musectl==0.5.0`, the newest version. It names the
  command that installs the newest stable release, also as `unpin` in the JSON.

## [0.6.0rc1] - 2026-12-28

### Added

- `musectl update` upgrades a copy installed with `uv tool install` and downloads the Chromium build that
  the new version needs. It runs only when called; musectl never looks for a new version by itself.
- `musectl demo voice|image|video` saves a bundled sample without an account, a browser or quota. The JSON
  marks it with `"sample": true` and names the command that generated it. The image and the video are
  smaller copies of what Muse returned.

## [0.5.1] - 2026-12-30

### Security

- `./.env` in the working folder no longer sets `MUSECTL_HOME`; a command that finds that line there exits 2,
  unless the environment sets the variable. The file also no longer loosens `MUSECTL_NO_SPEND`,
  `MUSECTL_MAX_GENERATIONS` or `MUSECTL_HISTORY`, or replaces `MUSECTL_PROFILE`, when `<home>/.env` sets them.
  A file named with `--env-file` or `MUSECTL_ENV_FILE` works as before.
- The browser asks for the Chromium sandbox on Windows and macOS.

## [0.5.0] - 2026-12-28

### Added

- Each GitHub Release attaches a CycloneDX SBOM of the run-time dependencies (`musectl.cdx.json`) and
  carries a build-provenance attestation for the Claude Desktop bundle `musectl.mcpb`.
- The [Architecture](docs/ARCHITECTURE.md) page shows the components, the package imports, the sign-in,
  one generation and the states of a run as diagrams.

### Changed

- `MUSECTL_MAX_GENERATIONS` and `MUSECTL_NO_SPEND` also bind the MCP generation tools. The cap counts
  the runs of the command line and the tools together, and `mcp run` offers no generation tool while
  `MUSECTL_NO_SPEND` is on.
- When a limit, the duplicate guard or an unreadable history refuses an MCP generation, the answer
  sends the agent to the person and does not say how to get past it. A run made with `--repeat` or
  `repeat: true` records it in its options.
- The duplicate guard and `MUSECTL_MAX_GENERATIONS` cover every profile that holds the same Muse
  account, and the duplicate guard covers every command that makes the same media: `video r2v` after
  an uncertain `video t2v` with the same prompt is refused. The refusal names the profile. A profile
  whose account could not be read counts as well, because it may hold the same account, and does not
  generate at the same time as another profile.
- A generation whose run cannot be recorded in the history is refused before sending (exit 2, was
  a warning), because the duplicate guard and the spend cap count that record.
- On Windows, `session.json` is protected for the current user with the Windows Data Protection
  API (other programs running as that user can still read it); a plain-text file from an earlier
  release is still read and replaced with a protected one. On macOS and Linux, `session.json`
  stays plain text with mode `0600`. The change is one-way: any command that reads the session
  protects it, and musectl 0.4.0 then stops with `unexpected`. Upgrade every installation that shares
  the home folder, or run `musectl auth login` with the older version.
- The package, MCP Registry and MCP page descriptions name Meta Muse, images, video and speech
  first, and the home page and Security page answer whether musectl is safe to use.
- `llms.txt` names every command, among them `settings`, `voice custom`, `voice timings-model`,
  `chat send` and `history show`.
- The README shows the logo, names musectl as a Meta Muse CLI and MCP server, says whether it is
  safe to use and links the complete documentation in one file.
- The home page shows its main picture sooner on phones: the video previews load after the page.

### Fixed

- Incomplete PNG, WebP, JPEG, MP4 and MP3 generation results keep their detected format and
  extension and end as `output-mismatch` instead of succeeding; the file is kept. Saved generation
  files are hashed in pieces on read-back so a mismatch with the downloaded bytes keeps the file
  and ends as `capture-failed`, while a file that cannot be read back is kept with a warning.
- The website passes automated WCAG 2.2 A to AAA checks in both colour schemes: code on the home
  page is readable in the dark scheme and wide tables scroll by keyboard. A page that fails these
  checks is no longer published.

## [0.4.0] - 2026-12-24

### Added

- `voice custom create NAME --voice BASE [--speed N] [--style TEXT]` names a Muse voice
  with a speed and a style, `voice custom list` lists these voices and `voice custom delete NAME`
  deletes one. `voice tts --voice`, `--speaker` and the MCP speech tool take the name of a custom
  voice. The voices are kept in `custom-voices.json` in the home folder; a file that cannot be read is refused and never overwritten. The generation
  record also holds `speed`, `style` and `custom_voice` (part of #45).
- `settings show` prints the settings of the Muse account: theme colour, cloud browser and
  approval permissions, the model improvement switch, the voice of calls and the live avatar. It
  changes nothing, sends no prompt and needs the browser transport. Only the English page has
  been observed; a value that cannot be read is listed in `unread`. The mode (light or dark) is left out,
  because each browser keeps its own.
- `settings set NAME VALUE` changes the theme colour, the voice of calls, the live avatar, the
  connector and web access permission or the upload permission of the cloud browser of the Muse
  account. It reports success only after a new browser reads
  the new value, makes at most one changing click and never repeats a change that Muse did not confirm.
- `voice tts --timings` writes a `words/1` sidecar of word times beside the audio, and
  `voice timings-model` downloads the pinned model it needs. Without the optional extra
  `musectl[timings]` or the model, the run is refused before anything is sent. If the timings fail
  after the audio is saved, the audio stays and nothing is sent again (#7).
- Command-line spend guards for generation commands: a duplicate guard refuses a recent run of the
  same operation and prompt whose outcome is uncertain (still running, interrupted, or a failure
  not marked as nothing sent where no file was saved) with `duplicate-prompt` naming
  `musectl history show ID` unless `--repeat` is passed (succeeded runs are not refused; absent
  when `MUSECTL_HISTORY=off`); `MUSECTL_MAX_GENERATIONS` caps runs that may have been sent in the
  last 24 hours per profile (refused when `MUSECTL_HISTORY=off`); and `MUSECTL_NO_SPEND` (`true`,
  `1` or `yes`) refuses every generation and `chat send` before anything is sent or a browser starts. Checks run
  while the generation lock is held (part of #45).
- `musectl chat send TEXT [--chat main|new|ID] [--timeout S] [--json]` sends one plain-text
  message to a Muse chat over the browser under the generation lock and returns Muse's text reply.
  Multiple reply rows are joined with a blank line, media in the reply is reported without
  downloading, and media limit notices end as `quota-exhausted`. It is not recorded in generation
  history and is not exposed as an MCP tool. Whether a text message uses quota is not measured.
- Every problem object has `docs`, the command that explains it offline, and `musectl docs` takes a
  problem type as topic, for example `musectl docs busy`. The user skill states the version it
  describes and sends an agent to these pages
  ([#26](https://github.com/ffroliva/musectl/issues/26)).
- A run is refused before anything is sent when the weekly quota is proven used up. Usage is read
  first with `--cost` and after a run that ended with `quota-exhausted`
  ([#59](https://github.com/ffroliva/musectl/issues/59)).
- Every generation has a record, `generation-record/1`: tool version, prompt, options, reference
  files with their SHA-256, conversation id, saved file with its SHA-256, spend and problem.
  Generation commands and MCP tools return it as `record` with `--json`, also when a started run
  fails, and `musectl history show ID` returns it again. `schemas/generation-record-1.schema.json`
  defines it. The history database moves to schema version 2 and keeps its rows; an older musectl
  refuses to open it ([#67](https://github.com/ffroliva/musectl/issues/67)).
- The knowledge notes in `docs/okf/` are an Open Knowledge Format 0.3 bundle: the front matter of
  each page states what it describes and on which days it was checked. A new page describes the
  Settings dialog of muse.ai.
- A generation that ends with a text reply reads the usage once, without sending the prompt
  again. With at least 100 % of the weekly quota used and a status other than `SUFFICIENT` it
  fails as `quota-exhausted` (exit 47) with the reset time; otherwise it stays `no-media`, with
  the quota status added to `detail`. This is tested only on a local page: what muse.ai shows when
  the quota runs out has not been observed (part of #38).
- A root `SECURITY.md`, and bug report and feature request forms that say what never to attach
  to a report.
- `docker/` holds a Dockerfile and a compose file that run musectl apart from the host, with the
  musectl home in a named volume and the MCP generation tools off. No image is published, and
  sign-in inside the container is not verified
  ([#52](https://github.com/ffroliva/musectl/issues/52)).
- `docs/ENGINE_RULES.md` states the ten operating rules, the tests that prove each one and the
  parts that are not yet enforced ([#45](https://github.com/ffroliva/musectl/issues/45)).
- `musectl mcp run --no-content-reads` leaves out the seven MCP tools that read chats, Feed,
  library and files. The server instructions say that they were removed on purpose, and a
  `no-media` error from a generation tool omits Muse's reply. The server instructions and every
  tool that returns content say that returned Muse content is untrusted private data, not to be
  copied elsewhere without the user's permission.
- `musectl mcp setup` says that the generation tools are off unless the client entry sets
  `MUSECTL_MCP_SPEND`.
- CI runs the test shards on Windows and macOS, and installs the built wheel for a first run on
  Windows, macOS and Ubuntu. Pull requests leave macOS out (#39).

- `musectl auth login` saves a short hash that identifies the account. `auth list` reports it as
  `account`, with the profiles sharing it in `same_as`, and `auth login` warns about a duplicate.
  Profiles of one account share one generation lock in `locks/`. A profile signed in earlier has
  no hash until `auth login` is run again.

- Profiles: several Muse accounts in one musectl home. `--profile NAME` on every command,
  `MUSECTL_PROFILE`, `musectl auth list` and `musectl auth use NAME`. Each profile keeps its own
  session, history and conversation cache in `profile_<name>/`; settings, the voice catalog and
  telemetry stay shared. A home made before profiles becomes the `default` profile on the first
  command. `auth login`, `status` and `logout` report the `profile` in their JSON. An MCP server
  keeps the profile it started on; restart a running `musectl mcp run` after upgrading.
  A Muse account belongs to a Meta account: two email addresses of one Meta account sign in
  to the same Muse account ([OKF-010](docs/okf/010-accounts.md)).

- `musectl voice list` lists Muse's voice catalog (1,249 voices on 2026-12-16) with each voice's
  id, name, gender, accent, tone and description, filtered by `--gender`, `--accent`, `--tone`
  and `--search`. The first run reads the catalog over the Noise transport and saves it as
  `voices.json`; later runs read the saved copy, and `--refresh` reads Muse again and reports
  the voices added, removed and changed. It spends no quota.
- `--chat main|new|ID` on `voice tts`, `image t2i`, `image i2i`, `video t2v`, `video i2v` and
  `video r2v`, and a `chat` parameter on the MCP generation tools, send the prompt to the main
  chat, to a new side chat, or to the side chat with that conversation id. The output reports
  the chat in a `chat` field. An id that is not a chat is `not-found` and nothing is sent.

### Changed

- **MCP generation is off unless `MUSECTL_MCP_SPEND` is `true`, `1` or `yes`.** Existing
  `musectl mcp setup` entries, the Codex plugin and `uvx musectl mcp run` lose the generation
  tools on upgrade until the variable is set, with `"env": {"MUSECTL_MCP_SPEND": "true"}` in a
  JSON entry or `env = { MUSECTL_MCP_SPEND = "true" }` in the Codex `config.toml`.
- The weekly usage upload happens only after `musectl telemetry on`, on every machine; the rule
  that asked for consent by time zone is removed. Every install without a recorded consent stops
  uploading, including one where `musectl telemetry on` was run outside the EU/EEA. An install
  that was told the upload needed no consent prints the notice once more. `musectl telemetry on`
  prints what is sent and records the notice as seen. Local counting stays on
  ([#40](https://github.com/ffroliva/musectl/issues/40)).
- `musectl auth logout` deletes the whole profile folder, run history and conversation cache
  included, not only the session and cache. It asks first; `--yes` (`-y`) skips the question and is
  required when standard input is not a terminal or with `--json`.
- The `musectl_list_voices` MCP tool returns the voice catalog, as `musectl voice list --json`
  does, with the same filters and `refresh`, instead of the documented subset.

- A rate limit (HTTP status 429) stops the command. A read answered with 429 is no longer retried
  after 2, 5 and 15 s, so `chat sync` and `chat media` stop at the first one; a 503 is still
  retried. `auth status` with `--transport auto` ends as `rate-limited` (exit 42) instead of
  trying the browser (#38).
- The advice of a `no-media` problem names a refused prompt and a used-up quota as possible
  causes (#38).

### Fixed

- Several processes that use a home without a history database at the same moment no longer
  fail for some of them, and local telemetry no longer drops a count when its switch to
  write-ahead logging finds the new database held by another process.
- A run that meets the weekly video limit ends as `quota-exhausted` (exit 47) as soon as muse.ai
  shows its notice. It used to wait three more minutes and end as `no-media`. A refused prompt
  stays `no-media`, because Muse words each refusal itself. Both replies are recorded in OKF-011
  ([#51](https://github.com/ffroliva/musectl/issues/51), part of #38).
- `image t2i` and `image i2i` read the picture in the viewer's slide. The full-size preview that
  muse.ai shows for a moment before it no longer ends a run as `ambiguous-result`.
- `auth login --profile Work` no longer replaces the session of the profile `work` on Windows and
  macOS; a name that differs only in case is refused.
- A cancelled `auth login` for a new profile leaves no folder behind, which made other commands
  stop with "several profiles and none chosen".
- An interrupted move of a home made before profiles keeps the database log with its database.
- `auth login` survives a lost request to Muse, pauses between its checks, and names the last
  failed check when it times out ([#73](https://github.com/ffroliva/musectl/issues/73)).
- A run whose process was killed no longer stays `running` in the history. `history list`, the MCP
  tool `musectl_history` and the next generation mark it `interrupted`, including runs recorded
  before this change; a live run is left alone. `Ctrl+C`, `SIGTERM`, `Ctrl+Break` and a cancelled
  MCP call now record `interrupted` instead of `fail`, and `history list --failed` includes both
  ([#68](https://github.com/ffroliva/musectl/issues/68)).
- A page load that muse.ai answers with HTTP status 429, 401, 403 or 5xx stops a generation
  command, `credits` and `auth status` over the browser, even when the page shows the chat; no
  prompt is sent. 429 is `rate-limited` (exit 42), 401 and 403 are `not-logged-in` (exit 3) and 5xx
  is `network` (exit 42). `auth status` names the status. A 429 or 5xx without a page was reported
  as `not-logged-in` (part of #38).
- `auth login` ends as `rate-limited` at once when its page load is answered with 429, instead of
  waiting 300 s for sign-in; after 401 or 403 it keeps waiting (part of #38).
- `credits` ends as `rate-limited` when a Settings request is answered with 429 and no usage
  figures arrive, instead of `usage-unavailable` (part of #38).

- The documentation site keeps its header when a docs page is opened from the home page: the header no longer turns black and hides the project name.
- The documentation site keeps the repository button on screen while the search box is open.
- The full-screen search on small screens no longer covers the number of matching documents.
- CLI and MCP generation require a single full prompt match. A shortened row, a longer
  message containing the prompt or duplicate matches no longer suffice to save media.
  A rendering that drops literal characters reports `submit-unconfirmed`.
  Loss of attribution after acceptance reports `ambiguous-result` (exit 44) before saving (#37).

- `auth login` verifies cookies directly with Muse in any display language. A visible
  composer cannot override a failed check ([#33](https://github.com/ffroliva/musectl/issues/33)).
- The browser driver uses DOM structure and control attributes independently of translated
  labels. Generation stops before submission if the submit control is missing or ambiguous.
- The documentation no longer states that every video clip is 10 seconds long: a length in
  seconds written in the prompt has been followed, from 4 to 30 seconds. `video --help` and the
  advice on a `--duration` flag say the same.
- The main chat has one cache key, whichever form reads it. `chat list` and `chat sync --all`
  record the main chat's conversation id; `chat show ID` and `chat sync ID` with that id then
  store under `main`, and messages already cached under the id join the main chat. `chat list
  --cached` lists the main chat once, and `search` returns each of its messages once (#16).

## [0.3.0] - 2026-12-15

### Added

- The plugin skill also describes the terminal path: installation, the generation commands
  with `--json`, the RFC 9457 problem object and the typed exit codes.
- `musectl chat media [ID|main]` lists or downloads a conversation's generated media, filtered by
  `--type`, `--ext` and `--since` (a date, read as midnight UTC, or a date and time with a
  timezone). A download reports what was saved, skipped, left untouched (`conflicts`) and could
  not be read (`failed`) and continues past a failed item; a rate limit stops it with the untried
  items in `remaining`; a source that is not a workspace path is counted as `unknown`. The MCP
  tool `musectl_list_chat_media` lists only.
- `musectl library list|get` and `musectl files ls|get` list and download library items and
  workspace files. Listings report whether they were truncated; downloads list the files they
  left untouched under `conflicts` and exit 0. The MCP tools `musectl_list_library` and
  `musectl_list_files` list only.
- `musectl chat sync --all [--max-chats N]` lists every conversation and syncs, over one
  connection, up to `--max-chats` of those that are new or changed since their last sync:
  never-synced ones first, failed ones last. It stores each one's title and time. A conversation
  whose read fails on its own is counted as failed without stopping the run; a lost connection,
  an expired session, a 503 that outlasts the retries or three network failures in a row stop it
  with the counts so far and that problem's exit code, and those three conversations are not
  counted as failed. When Muse limits the requests or the request budget runs out, it keeps what
  it saved, reports the conversations left and exits 0; running it again continues with them. A
  run that stops before the conversation list is read reports `remaining` as `null`.
- Noise requests are paced: one at a time, 0.4 s plus a random 0 to 0.6 s apart, at most 500 per
  command or MCP tool call. A read answered with HTTP status 429 or 503 is retried after 2, 5 and
  15 s over the same connection, and every other request waits as well; a 429 at sign-in or
  when the connection opens holds requests back too. The new
  [`rate-limited`](docs/problems.md#rate-limited) problem (exit 42) reports a 429 that persists or
  a used-up budget; a 503 that persists stays `network`.
- `musectl search TEXT [--chat ID|main] [--limit N] [--json]` and the `musectl_search` MCP tool
  find words in the cached conversations with no network. The cache moves to schema version 2
  with a full-text index, built once the first time an older `cache.db` is opened; where
  Python's SQLite lacks FTS5, only `search` is unavailable.
- `musectl feed sync` stores the recent Muse Feed in `cache.db`; `musectl feed show` reads it
  offline as Markdown or JSON, and `musectl_show_feed` exposes the same JSON through MCP.

- A weekly upload of the local usage counters to `musectl-telemetry.ffroliva.workers.dev`: a
  one-time notice on stderr first, consent through `musectl telemetry on` in the EU/EEA, completed
  weeks only, at most one attempt a day, sent from a detached process. `musectl telemetry show`
  prints the exact JSON of the next report and `musectl telemetry status` says whether the upload
  is on and why. `MUSECTL_TELEMETRY=0`, `DO_NOT_TRACK=1` and `musectl telemetry off` stop it.

- `--debug-wire` (accepted before or after the command) prints one stderr line per Noise request and
  response with the route, status and the JSON body reduced to key names and value types; it never
  prints a value, token, query value, cookie or text.
- The disclaimer and the privacy and security pages describe both transports, the applicable Meta terms, prohibited uses and a takedown policy.
- `--transport auto|noise|browser` (and `MUSECTL_TRANSPORT`), and `musectl chat list`, `show` and
  `sync` to read conversations and keep a local copy in `cache.db` (`--cached` reads it with no
  network; `main` names the main chat). `auth status` reports its `transport`; `auth logout` also
  empties the cache. The `musectl_list_conversations` and `musectl_show_transcript` MCP tools
  return the same objects.
- Weekly usage and failure counters stored in `telemetry.db` (53-week
  retention, fail-open on storage errors), with `musectl telemetry status`, `show`, `on` and
  `off [--delete]`, and opt-out via `MUSECTL_TELEMETRY=0`, `DO_NOT_TRACK=1` or `telemetry.off`.
- `musectl config list`, `get`, `set`, `unset` and `path` read and change `MUSECTL_TRANSPORT` and
  `MUSECTL_HISTORY` in `<home>/.env` and `./.env`, as `gflow config` does for gflow-cli. A flag
  overrides an environment variable, then `./.env`, then `<home>/.env`. A stored invalid value stops
  every command except `config` and `docs` with a problem that names the repair.
- `--env-file PATH` (and `MUSECTL_ENV_FILE`) names a `.env` file that takes the place of `./.env`.
  `--transport` and `--env-file` are accepted before or after the command.
- Library listing, resolution and download core: pages a library view inside one session with
  deduplicated identifiers and view-aware media filtering, skips existing media files by size while
  comparing document files byte for byte, reports conflicts per item without stopping remaining
  downloads, publishes only complete files, and saves active document extensions as `.bin`.

### Fixed

- `musectl auth status` over the Noise transport no longer reports a missing chat box when the
  session is missing, unreadable or refused; it reports `the saved Muse session is missing, cannot
  be read, or is no longer accepted`.
- `MUSECTL_HOME` expands a leading `~` whether it comes from the environment or a `.env` file.
- `chat sync --from-beginning` no longer marks cached messages as removed when the history read
  reports earlier messages it did not return.
- Clearing run history truncates its SQLite write-ahead log.
- `--transport noise` now exits 2 with nothing sent for `voice`, `image`, `video`, `credits` and
  `auth login`, which only the browser transport can run; it was ignored before.

### Changed

- `musectl chat show` omits media references whose sources are not workspace paths.

## [0.2.0] - 2026-12-14

### Added

- MCP server: `musectl mcp run` serves eight tools over stdio (credits, sign-in status, voices,
  documentation, run history, and speech, image and video generation), using the `mcp` SDK
  (`mcp>=2.3,<2.4`); see `docs/MCP.md`.
- MCP generation has per-process spend limits, a duplicate-prompt check by command and prompt for
  fifteen minutes after an attempt ends, output and reference paths confined to `--root`, and
  `--no-spend` to remove the generation tools.
- `musectl mcp setup --target claude-desktop|codex` adds the server to a client's configuration,
  leaving an existing entry untouched and keeping one backup.
- Releases attach `musectl.mcpb`, a Claude Desktop bundle, and the repository carries a Claude
  Code plugin marketplace and a Codex plugin manifest. In the bundle and the Claude Code plugin,
  generation stays off until `acknowledgeSpending` is ticked (`MUSECTL_MCP_SPEND`).
- Run history of generation runs on the local machine, with `musectl history list` and
  `musectl history clear --yes`; `MUSECTL_HISTORY` (`store`, `redacted` or `off`) sets whether
  prompts are kept.
- `--cost` on generation commands reports the weekly usage percentage before and after a run.
- `--out-dir` on image commands, as an alias of `--out`.
- MIT License, shipped in the wheel and the source distribution.
- Documentation site: interactive home page with a command builder, sample media, a FAQ and
  animations that stop under reduced motion.
- Documentation site: voice selection page with samples and dialogue recipes.
- Documentation site: "Your data" privacy page, covering local storage, network traffic and
  Cloudflare Web Analytics.
- Documentation site: search metadata, `llms.txt`, `llms-full.txt` and an interactive 404 page.

### Changed

- The voice list ships in the wheel for `musectl docs voice-list`, with a `Measured` column in
  place of the ID column.
- `Ctrl+C` reports an `interrupted` problem (status 499, exit 130), also with `--json`.
- A missing chat reports `not-logged-in` with the same details in generation commands and
  `auth status`: expired session, slow page load or page change.
- The HTML entity check covers decimal, hexadecimal and HTML5 named entities and accepts text
  such as `R&D;`; speaker turns holding only punctuation are refused before anything is sent.

### Fixed

- Library downloads keep known media and document extensions, use returned page counts for offsets,
  and reject invalid folder names before downloading.
- Chat matching uses a shortened message row only for prompts longer than 766 characters.
- A file name collision after generation retries under a short name.
- Image files are named from their detected format, and `.jpeg` and uppercase suffixes are accepted.
- An `--out-file` name without a suffix gets the suffix of the saved file's format.
- A trailing output option produces a usage error instead of a crash.
- Usage-error suggestions keep output values such as `--out=VALUE`, and a directory named like a
  `.png` file is refused.

### Security

- Captured media is bounded in size by kind, and a source from another origin is refused.
- `auth login` saves only the cookies and origin storage of `muse.ai`, names the cookie domains
  kept and dropped, and signs in with a temporary browser profile that is deleted afterwards.
- `auth login` and `auth logout` remove the browser profiles left by earlier releases and by
  interrupted sign-ins. One sign-in runs at a time; a second one fails with `busy`.
- A sign-in that leaves nothing for `muse.ai` fails with `not-logged-in` and keeps the earlier
  session.
- On macOS and Linux the home folder is set to `0700` and `session.json` to `0600`.
- Releases start from a signed version tag and publish to PyPI through Trusted Publishing, with a
  GitHub Release and an MCP Registry entry.
- CI runs the bandit rules, pip-audit, gitleaks and zizmor, and Dependabot proposes updates.

## [0.2.0rc1] - 2026-12-13

### Added

- **Sign-in.** `auth login`, `auth status` and `auth logout`, with a per-user session store
  (`~/.musectl`, or `MUSECTL_HOME`) and a lock that allows one generation at a time.
- **Speech.** `voice tts` with one voice or several speakers, written as MP3.
- **Images.** `image t2i` and `image i2i`, written as WebP, with `--aspect` `16:9`, `9:16` or
  `1:1`.
- **Video.** `video t2v`, `video i2v` and `video r2v`, written as MP4. Every clip is 10 s.
- **Offline documentation.** `musectl docs` (long name `musectl documentation`) lists the pages shipped in the package, prints one, and
  searches them with `--search`; `--json` works on all three.
- **Recipes.** `musectl docs recipes` walks through common jobs and states what a run costs.
- **Command-line help.** A mistyped command, subcommand, option or choice exits 2 and suggests
  the corrected command line. `--version` prints the version, and every subcommand's `--help` shows an
  example.
- **`mctl`**, a short alias of `musectl`.
- **More problem types**, among them `browser-unavailable` for a browser that cannot start.
- **Result checks.** The type of each file, and the aspect of each image and video, are checked
  against the request.
- **Checks before spending.** A run that cannot succeed, such as an empty speaker turn or a
  markdown link in an image prompt,
  is refused before anything is sent, and error output carries no session URL.
- **Root documentation**, including this changelog, the disclaimer, the known issues and the
  third-party notices.

### Changed

- The tool is renamed from `muse-media` to `musectl`, so that the name also covers more than
  media. The command, the package, `MUSECTL_HOME`, the session folder `~/.musectl` and the problem
  `type` URLs follow. A session saved by an earlier build is not read: sign in again.
- Failures carry a stable exit code per problem type; 0.1.0 exits 1 for every failure.
- With `--json`, a failure is printed on stdout as `{"status": "fail", "error": ...}`.
- The code is organised in `domain`, `application`, `adapters` and `cli` layers.

## [0.1.0] - 2026-12-13

### Added

- `muse-cli`, renamed to `muse-media` before publication, with the `credits` command: plan usage
  and additional token balance.
- Pre-flight checks of speech scripts, run before any Muse quota is spent.
- RFC 9457 problem details for failures (`not-logged-in`, `usage-unavailable`), listed in
  `docs/problems.md`.
- A spike that captures Muse audio by pressing Play, and notes on how muse.ai behaves
  (`docs/okf/`).
- A manual PyPI publish workflow that uploads the wheel through Trusted Publishing.

[Unreleased]: https://github.com/ffroliva/musectl/compare/v0.5.0...HEAD
[0.5.0]: https://github.com/ffroliva/musectl/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/ffroliva/musectl/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/ffroliva/musectl/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/ffroliva/musectl/releases/tag/v0.2.0

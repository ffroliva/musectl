# Architecture

musectl is a single Python package arranged as ports and adapters. Its four runtime
dependencies are `cryptography`, `mcp`, Playwright and `websockets`.

## Layers

| Layer | Holds | May use |
|---|---|---|
| `domain` | Requests, validation, problem types, file inspection, usage parsing, run records | standard library |
| `application` | The `generate` use case and the ports it needs, and the word timings use case with its aligner and sidecar ports | `domain` |
| `adapters` | The muse.ai browser and Noise gateways, session store, lock, file output, run history, cache, telemetry | `domain`, `application` ports, Playwright, `cryptography`, `websockets`, SQLite, and `faster-whisper` when installed |
| `account` | A self-contained module: the reads of approvals, goals, scheduled tasks and connectors, the change that pauses or resumes a task, their port and its reply parser | `domain` |
| `configurator` | `Deps` and the functions that build every adapter | all of the above |
| `demo` | A self-contained module: the bundled samples and the use case that saves one | `domain`, `application` |
| `updates` | A self-contained module: the update use case, its port and its `uv` adapter | `domain` |
| `cli` | Argument parsing, output, exit codes | `domain`, `application`, `account`, `configurator`, `demo`, `updates`, `mcp` |
| `mcp` | The MCP server and its tools | `cli`, `domain`, `application` ports, `configurator`, the `mcp` package |

`configurator.py` is the composition root and the only module outside `adapters` that imports
one of them; `tests/test_configurator.py` enforces this. `default_deps()` builds the real
gateway, lock, history and Noise ports into a `Deps`, which `cli` passes to each command, so
tests can pass replacements. Offline commands, such as `config`, `docs`, `history` and
`telemetry`, take their adapters from the configurator's functions. Each function imports its
adapter only when it is called, so parsing a command loads no browser or session adapter. `mcp`
receives the same `Deps` and calls the functions the commands call.

A use case names a port for the capability it needs. `AuthPort`, `UsagePort`,
`AccountSettingsPort`, `MediaGeneratorPort` and `ChatSendPort` each hold one capability of the
browser session, and `GenerationPort` joins the two that `generate` calls. `MuseGateway` joins
them all, and `LocalCache` joins `CachePort` and `FeedCachePort`, for `Deps`.

`adapters/browser` imports in one direction: `gateway`, then `turn` and `settings`, then
`navigation`, then `selectors`. `turn` and `settings` do not import each other; the gateway
passes `turn` the function that reads the quota. `tests/adapters/test_browser_layers.py`
enforces the order.

`demo` and `updates` are modules: packages that hold their use case and adapters together because no
other package shares them. Each `__init__.py` lists the names that others may import, and the
files that start with `_` are private. `tests/test_module_boundaries.py` enforces this for every
package.

### Components

Commands and tools reach the outside only through ports. The configurator builds the adapters
that implement them. The diagram shows the main ports; `application/ports.py` holds them all.

```mermaid
flowchart TD
    accTitle: Components of musectl
    accDescr: A person uses the command line and an AI agent uses the MCP server. Both call the use cases, which need ports. The browser gateway implements MuseGateway and the Noise gateway implements the conversation and library ports, both reaching muse.ai, and the history, lock and output adapters implement the ports that reach the local disk.
    person([Person]) --> cli[cli]
    agent([AI agent]) --> mcp[mcp]
    cli --> usecases
    mcp --> usecases
    usecases["application: use cases"] --> page{{MuseGateway}}
    usecases --> reads{{"ConversationPort<br/>LibraryPort"}}
    usecases --> local{{"History, Lock, Output"}}
    page -. implemented by .-> browser[PlaywrightGateway]
    reads -. implemented by .-> noise[NoiseGateway]
    local -. implemented by .-> files["AccountHistory, FileLock<br/>FileOutput"]
    browser -- Chromium --> muse[(muse.ai)]
    noise -- WebSocket --> muse
    files --> disk[(Local disk)]
```

### Packages

An arrow means "imports". `tests/docs/test_architecture_diagrams.py` compares the arrows with
the source.

```mermaid
flowchart TD
    accTitle: Imports between the packages of musectl
    accDescr: The command line and the MCP server import the configurator, the application and the domain, and each other. The command line and the configurator import the account module, which imports only the domain. The configurator imports the adapters. The adapters import the application and the domain. The command line also imports the demo module, which imports the application and the domain, and the updates module, which imports only the domain. The application imports only the domain, which imports none of them.
    cli --> mcp
    mcp --> cli
    cli --> configurator
    mcp --> configurator
    cli --> application
    mcp --> application
    cli --> account
    cli --> domain
    mcp --> domain
    configurator --> account
    configurator --> adapters
    configurator --> application
    configurator --> domain
    adapters --> application
    adapters --> domain
    application --> domain
    account --> domain
    cli --> demo
    demo --> application
    demo --> domain
    cli --> updates
    updates --> domain
```

## Folder layout

```text
src/musectl/
|-- domain/
|   |-- media.py          MediaKind, Turn, audio format detection
|   |-- inspect.py        width, height and duration read from image and video bytes
|   |-- requests.py       image and video requests and their prompt wording
|   |-- speech.py         speech requests and their prompt wording
|   |-- script.py         speech script checks
|   |-- problem.py        RFC 9457 problem types
|   |-- library.py        workspace paths, library views, items and pages
|   |-- media_filter.py   selection of media by type and extension
|   |-- history.py        run records and prompt hashing
|   |-- transport.py      transport choices and the engines of each capability
|   |-- usage.py          plan usage parsing
|   `-- account_settings.py  values of the Settings dialog
|-- application/
|   |-- ports.py          what the use cases need: one port per capability
|   |-- generate.py       one validated generation
|   |-- conversations.py  listing, showing and syncing chats
|   |-- chat_media.py     downloading the media of one chat
|   `-- library.py        listing, resolving and saving library items
|-- account/              approvals, goals, scheduled tasks and connectors; `_` files are private
|-- adapters/
|   |-- browser/          the page driver; each module imports only those below it
|   |   |-- gateway.py    PlaywrightGateway and its time limits
|   |   |-- turn.py       sends one prompt and reads the result
|   |   |-- settings.py   usage and the Settings dialog
|   |   |-- navigation.py browser, chat pages, sign-in and session check
|   |   `-- selectors.py  selectors, in-page scripts and reply patterns
|   |-- session_store.py  the home folder
|   |-- lock.py           FileLock
|   |-- output.py         FileOutput, and FolderOutput for downloads into a folder
|   |-- history_sqlite.py SqliteHistory, the run history database
|   `-- docs_pages.py     the pages `docs` reads
|-- demo/
|   |-- __init__.py       the public names: demo, SAMPLES, Sample and Demo
|   |-- _demo.py          the samples and the use case
|   `-- _files.py         where the samples are kept
|-- updates/
|   |-- __init__.py       the public names: update and Updated
|   |-- _update.py        the use case and the Installation port
|   `-- _uv.py            an installation made with uv
|-- configurator.py       Deps and the adapter factories, the composition root
|-- cli/                  one module per command group
`-- mcp/
    |-- server.py         settings and stdio transport
    |-- result.py         the result envelope
    |-- read_tools.py     the tools that spend no quota
    `-- spend_tools.py    the tools that spend quota
```

## Sign-in

The browser handles user interaction and supplies cookies scoped to the authentication
endpoint. The HTTP client in `adapters/noise/bootstrap.py` validates the cookies with the
same check that precedes the Noise connection. Validation alone does not wake the Muse
virtual machine or open a WebSocket. The browser adapter saves the confirmed state.

After the session is saved, `auth login` reads the account over the Noise transport and saves
its fingerprint in the profile. A failed read does not undo the sign-in.

```mermaid
sequenceDiagram
    accTitle: Signing in
    accDescr: The person signs in within a browser window, musectl checks the cookies with muse.ai and saves the session, then reads the account. If the account cannot be read, the sign-in stays and the limits count the runs of every profile.
    actor Person
    participant Login as auth login
    participant Browser as PlaywrightGateway
    participant Muse as muse.ai
    participant Store as Profile folder
    participant Noise as NoiseGateway
    Person->>Login: musectl auth login
    Login->>Browser: login (300 s limit)
    Browser->>Muse: open a visible window
    Person->>Muse: sign in
    loop until the sign-in is confirmed
        Browser->>Muse: check the cookies over HTTPS
    end
    Browser->>Store: save the session, Muse domains only
    opt transport is not browser
        Login->>Noise: list one chat
        Noise->>Muse: read over WebSocket
    end
    alt account read
        Login->>Store: save the account fingerprint
        Login-->>Person: signed in, with a warning if another profile holds the account
    else account not known
        Login->>Store: save no fingerprint
        Login-->>Person: signed in, the limits count every profile
    end
```

## The path of one generation

1. `cli` parses the command line and builds a request. Its constructor validates the prompt,
   script, speakers and input images.
2. `generate` stops if `MUSECTL_NO_SPEND` is set. It checks the destination by creating and
   deleting a probe file, so that an unwritable target fails before quota is spent.
3. The lock is taken, then the duplicate guard and `MUSECTL_MAX_GENERATIONS` are checked against
   the history. The run is recorded in the history before the prompt is sent, and its outcome
   afterwards; if the run cannot be recorded, generation stops before sending.
   An outcome that cannot be written only warns, because the result exists by then.
4. The gateway opens muse.ai headlessly with the saved session. It stops if the page load is
   answered with HTTP status 429, 401, 403 or 5xx, whatever the page shows; otherwise it waits
   for the chat history to load, and stops if Muse is still answering.
5. Input files are attached, the message box is filled, and the gateway waits for an
   unambiguous, enabled submit control, including for prompts without files.
6. The rows already in the chat are recorded, then Enter is pressed. From this point nothing
   is retried.
7. The page is polled until the result card for this turn is ready, then the file is read
   from inside the page.
8. The bytes are inspected, written to disk and compared with the request (file type, complete
   file, aspect ratio). The outcome is recorded, then the lock is released.

```mermaid
sequenceDiagram
    accTitle: One generation
    accDescr: The generate use case checks the limits, takes the lock, records the run, sends the prompt once, saves and checks the file, records the outcome and releases the lock.
    participant Caller as cli or mcp
    participant Generate as generate
    participant History
    participant Lock
    participant Gateway as PlaywrightGateway
    participant Muse as muse.ai
    participant Output
    Caller->>Generate: validated request
    Generate->>Output: check the destination
    Generate->>Lock: take, or exit 11
    Generate->>History: read recent runs
    Note over Generate: refuse a duplicate or a reached cap
    Generate->>History: record the run, or stop
    Generate->>Gateway: generate
    Gateway->>Muse: open the chat, fill in the prompt
    Gateway->>Muse: press Enter once
    Note over Gateway,Muse: from here on nothing is sent again
    loop until the result is ready
        Gateway->>Muse: poll the page
    end
    Gateway-->>Generate: file bytes
    Generate->>Output: write the file
    Note over Generate: check type, completeness and shape
    Generate->>History: record the outcome
    Generate->>Lock: release
    Generate-->>Caller: saved file, or a problem
```

### The states of a run

A run enters the history just before the prompt goes out, so a request refused by a limit, the
lock or the destination check leaves no run. With `MUSECTL_HISTORY=off` no run is kept.

```mermaid
stateDiagram-v2
    accTitle: The states of a recorded run
    accDescr: A run starts as running and ends as ok, fail or interrupted. A run whose process died is closed as interrupted by a later command.
    [*] --> running: recorded before sending
    running --> ok: file saved and checked
    running --> fail: a problem ended the run
    running --> interrupted: Ctrl+C, or the process died
    ok --> [*]
    fail --> [*]
    interrupted --> [*]
```

A later command closes the run of a dead process, once the free lock proves that the process is
gone. Every run counts towards `MUSECTL_MAX_GENERATIONS` except a `fail` whose problem means that
nothing was sent. A run that may have been sent and saved no file is uncertain: the duplicate
guard refuses the same prompt for the same media until 15 minutes after that run ended.

### Prompts sent to the chat

| Mode | Message |
|---|---|
| Speech, one voice | `Generate voice audio: --voice "..." --speed N --format mp3 --text "..."` |
| Speech, speakers | `Generate conversation:` with one `--speaker Name=Voice` line each, a `--speaker-description "Name=style"` line for each speaker with a style, then `--speed`, `--format`, `--text` |
| Speech, one voice with a style | The speakers' form with the single speaker `Narrator`, whose label starts every line that is not blank |
| `image t2i` | `Generate an image[, aspect ratio W:H]: <prompt>` |
| `image i2i` | `Edit the attached image into a new image[, aspect ratio W:H]: <prompt>` |
| `video t2v` | `Generate a video[, aspect ratio W:H]: <prompt>` |
| `video i2v` | `Animate the attached image into a video, using it as the first frame[: <prompt>]` |
| `video r2v` | `Generate a video[, aspect ratio W:H], using the attached images as references (not as the first frame): <prompt>` |

The speed is 100 and there is no style unless a [custom voice](USAGE.md#musectl-voice-custom-create) sets them.

## Matching the result to the turn

One chat holds every earlier result, so a new result has to be told apart from old ones. The
observed markers are recorded in [OKF-007](okf/007-chat-turn-markers.md) and
[OKF-008](okf/008-image-and-video-results.md).

- The chat history loads after the message box. musectl waits until the history is
  complete; otherwise an old clip would pass as new.
- The message ids present just before Enter are the baseline.
- Exactly one new user row must contain the complete prompt in its message paragraph.
  Line endings are normalized to LF. Case, spacing, punctuation and Unicode are preserved.
  A missing or ambiguous match at the acceptance deadline produces
  [`submit-unconfirmed`](problems.md#submit-unconfirmed).
- The result is the last card of the requested kind in the assistant rows between that row
  and the next user row. The accepted row can change its ID without changing its DOM node,
  and it can be redrawn: absent for a moment, then a new node with the same ID, as a new chat
  does when it gets its address. An absence longer than the acceptance wait, or still open at
  the deadline, is a loss of attribution.
  Capture checks the row and card before opening the media and after reading the bytes.
  An observed loss of attribution produces [`ambiguous-result`](problems.md#ambiguous-result)
  before any file is written.
- A nonempty baseline must retain at least one row. Visible text alone cannot distinguish
  a single identical submission from another tab.
- The notice of a reached media limit ends the run as
  [`quota-exhausted`](problems.md#quota-exhausted) once Muse has finished answering.
- Any other text-only reply that stays unchanged is reported as
  [`no-media`](problems.md#no-media), or as
  [`quota-exhausted`](problems.md#quota-exhausted) when the usage read that follows shows the
  quota used up.

Audio is captured by pressing Play and reading the loaded file. Images and videos are opened
in the page's viewer; the full file, not the thumbnail, is read.

## Concurrency

`generate.lock` is an operating system file lock (`msvcrt` on Windows, `fcntl` elsewhere), so
a crashed process leaves no stale lock. A second generation on the same profile, or on another profile of the
same account (`locks/<account>.lock`), exits 11 at once; nothing queues. A profile whose account is not
known also takes the `generate.lock` of every other profile, because each may hold the same account. A generation also exits 11 when the chat shows that Muse is still
working, for example on a prompt typed in another window. `credits` and the `settings` commands do not take the lock; of the `auth`
commands only `auth logout` does.

## Read transport

musectl has no HTTP transport for read operations.
[Issue #46](https://github.com/ffroliva/musectl/issues/46) proposes replaying the muse.ai
frontend's own traffic as plain HTTP for three reads.

`CAPABILITY_TABLE` in `domain/transport.py` gives the engines of those reads:

| Read | Capability | Engines |
|---|---|---|
| Chat list | `list-conversations` | Noise |
| Voice list | `list-voices` | Noise |
| Credits | `read-usage` | browser |

Decision (2026-12-20): no HTTP transport. The three reads keep the engines above.

Rationale:

- The chat list and the voice list run over the Noise transport only. They do not drive the page,
  and they have no browser path to compare an HTTP replay with. The measured run below recorded
  no same-origin HTTP request for either list; it opened Settings only, never the voice picker.
- Credits are read through the browser. The page gets them from a Next.js server action whose
  identifiers change with every Muse deployment
  ([OKF-006](okf/006-usage-and-token-balance.md)). Calling it outside the browser needs the
  current identifier and an accepted request. The measured run found no identifier without the
  browser, and its replay of the captured one was refused.

Measured on 2026-12-20 with one signed-in account, musectl 0.4.0rc1 on Windows, by
`tools/inspect/inspect_reads_http.py`:

| What | Result |
|---|---|
| From starting headless Chromium to the usage reply | 5.21 s |
| Plain HTTPS load of `/` with the saved cookies | status 200 in 0.37 s |
| Deployment identifier in that page | present, equal to the one the browser sent |
| Action identifier in `/` or in the 116 scripts it lists | absent |
| Script that holds the identifier and the name `fetchSubscriptionAction` | loaded by the browser, not listed by `/` |
| Replay of the captured request over plain HTTPS (headers listed below) | status 403 in 0.08 s |

The replay sent the captured body, the `accept`, `content-type`, `next-action`,
`next-router-state-tree` and `x-deployment-id` headers, an `Origin` header, the cookies and
musectl's own `User-Agent`. The browser's other headers and its `User-Agent` were not sent.

Not measured: the cause of the 403, and any other header set, because the probe stops at the
first status other than 200; whether a replay would return the same figures; and how the
identifiers change between deployments.

As a consequence, `musectl credits` keeps needing Chromium. Synthetic request and reply shapes
of the three reads are in `tests/noise/test_gateway.py` (chat list and voice list),
`tests/scripts/test_inspect_reads_http.py` and `tests/adapters/fake_muse.py` (credits).

## Testing topology

| Directory | Tests | Needs |
|---|---|---|
| `tests/domain/` | validation, inspection, problem types | nothing |
| `tests/application/` | the use case with replacement ports | nothing |
| `tests/cli/` | command line, output and exit codes | nothing |
| `tests/adapters/` | lock, output, session store; the gateway against local HTML pages | Chromium for the gateway |
| `tests/docs/` | documentation against the code | git |
| `tools/inspect/` | manual probes of the live site; excluded from the test run | a signed-in session |

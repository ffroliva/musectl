# Known Issues

Living list of behaviour that is broken, surprising or limited by design, with workarounds.

> Pair with [CHANGELOG.md](CHANGELOG.md) (what shipped per version) and [DISCLAIMER.md](DISCLAIMER.md) (legal and scope limits).

## Conventions

- **Status: Open**: still happens in the latest release. A workaround is listed where one exists.
- **Status: Mitigated**: a partial fix is in place.
- **Status: Resolved, unreleased**: fixed, and listed under `[Unreleased]` in the changelog.
- **Status: Resolved**: fixed in version `X.Y.Z`; the entry is kept for searchability.
- **Issue:** `#N` names the issue that tracks the entry, or `none`. Every open entry has this
  field. The changelog's Fixed bullets carry the same number as `(#N)`, or
  `(part of #N)` when the issue stays open.

---

## Open

### Chat media reads the latest 500 messages

- **Status:** Open · **Affected:** `chat media`
- **Issue:** none
- **Cause:** the command requests at most 500 messages from the conversation history.
- **Workaround:** none; media outside the returned history window is not listed.

### Spaces and podcasts have limited library coverage

- **Status:** Open · **Affected:** `library list --view spaces|podcasts`
- **Issue:** none
- **Cause:** the measured Spaces route returned no items, so populated item details are unknown. No podcast read route with verified item data is available.
- **Workaround:** Spaces can be listed; podcast listing is refused.

### A refusal has no type of its own, and a used-up plan quota has not been observed

- **Status:** Open · **Affected:** every generation command
- **Issue:** none
- **Cause:** Muse words each refusal itself, with no marker in the page, so a refusal in the browser ends as `no-media` with the start of the reply. The notice of the weekly video limit has been observed and ends the run as `quota-exhausted` (exit 47) at once; notices in other languages, or for other limits, have not. After any other text reply the usage is read once and the prompt is not sent again. With at least 100 % of the weekly quota used and a status other than `SUFFICIENT`, the run ends as `quota-exhausted` (exit 47); otherwise, or when the read fails, as `no-media` (exit 43). What muse.ai shows for a used-up plan quota, or for a limited or locked account, has not been observed; that handling is tested on a local page with invented replies. A page load answered with HTTP status 429, 401 or 403 stops the command before the prompt is sent; that too is tested only on the local page.
- **Noise transport:** A text-only limit notice during `video t2v` can end as `generation-timeout` (exit 44). A timeout records no quota refusal. The command cannot establish from that text whether the limit has reset.

### A recorded limit can hold generation over Noise after the limit has reset

- **Status:** Open · **Affected:** `voice tts`, `image t2i` and `video t2v` with `--transport noise` or `MUSECTL_TRANSPORT=noise`
- **Issue:** none
- **Cause:** Generation over Noise reads no usage, so the last `quota-exhausted` in the run history of the profile, of any media kind, blocks each kind until a later success of that kind. A video limit therefore blocks speech, and a limit recorded by an earlier version blocks after an upgrade, even if another kind has succeeded since.
- **Workaround:** After the limit resets, run the same kind of generation once with `--transport browser` in the same profile. Where Chromium cannot run, generation over Noise can stay blocked.

### Another tab can send an indistinguishable prompt

- **Status:** Open · **Affected:** concurrent submissions to the same chat
- **Issue:** none
- **Cause:** With the browser transport, a single new row with the same complete prompt does not identify the sending tab. If only the other tab's matching row is visible at capture time, its result can be selected. With `--transport noise`, Muse names the accepted prompt, but not the prompt of a file: when another prompt of the same chat may still owe a file, the command refuses before sending (`busy`) or ends as `ambiguous-result`. A second, late file of an earlier prompt that already has one is not recognised and can be taken for the new one.
- **Workaround:** Avoid concurrent submissions to the same chat. If the command reports [`submit-unconfirmed`](docs/problems.md#submit-unconfirmed) or [`ambiguous-result`](docs/problems.md#ambiguous-result), check the chat before submitting again.

### A dropped attachment is reported as `page-changed`

- **Status:** Open · **Affected:** commands that attach pictures
- **Issue:** none
- **Cause:** the likely cause is the upload, but the problem type names the page.
- **Workaround:** run the command again.

### A browser crash during attachment or typing is reported as `page-changed`

- **Status:** Open · **Affected:** every generation command
- **Issue:** none
- **Cause:** a crash while files attach or the box is filled is reported as `page-changed`, which is not retryable.
- **Workaround:** check the muse.ai chat, then run the command again.

### A reply without the requested media and without text waits out the deadline

- **Status:** Open · **Affected:** every generation command
- **Issue:** none
- **Cause:** `no-media` (or `quota-exhausted`, when the quota is used up) is reported when Muse answers with text. A reply holding only media of another kind ends as `generation-timeout`.
- **Workaround:** read the reply in the muse.ai chat.

### Markdown in prompts is only partly measured

- **Status:** Open · **Affected:** image and video prompts
- **Issue:** none
- **Cause:** the effect of markdown was measured for emphasis and backticks only. How links and HTML entities show in a chat message is not measured, so image and video prompts with a markdown link or an HTML entity are refused before anything is sent.
- **Workaround:** write prompts as plain text.

### A picture muse.ai does not accept ends as `generation-timeout`

- **Status:** Open · **Affected:** `image i2i`, `video i2v`, `video r2v`
- **Issue:** none
- **Cause:** observed with a 1x1 pixel PNG reference: no reply or result followed, and the command waited for its full deadline with weekly usage unchanged. The two prompts looked up in the chat were not there. The likely cause is the picture; other unsuitable pictures are not measured.
- **Workaround:** check the muse.ai chat; if the prompt is not there, use another picture.

### The muse.ai page can change at any time

- **Status:** Open, by design · **Affected:** every command that reaches muse.ai
- **Issue:** none
- **Cause:** the tool drives a page it does not control. When the page is not as expected, commands fail with exit 43 rather than guess. A renamed chat box reads as a missing session and exits 3.
- **Workaround:** none until a release follows the change.

### Browser controls depend on the page structure

- **Status:** Open · **Affected:** browser generation and `credits`
- **Issue:** none
- **Cause:** the saved page captures cover the composer and media controls. The public
  scripts define the [control identifiers](docs/okf/007-chat-turn-markers.md#control-identifiers)
  used in local tests with Spanish and Japanese labels. Their placement on signed-in
  submit, stop, attachment and settings controls remains unverified.

### Most commands run on one transport

- **Status:** Open · **Affected:** `--transport` and `MUSECTL_TRANSPORT`
- **Issue:** none
- **Cause:** `musectl` uses two transports: the **browser transport** (Chromium on `muse.ai`) and the **Noise transport** (HTTPS bootstrap to `https://muse.ai` and encrypted WebSocket `wss://hatch.metaaivm.com/v1/noise`). Only `auth status`, `voice tts`, `image t2i` and `video t2v` run on either.
  - **Noise transport only:** `chat list`, `chat delete`, `chat show`, `chat sync`, `chat media`, `search --live`, `library list`, `library get`, `files ls`, `files get`, `feed sync`, `approvals`, `goals`, `tasks` and `connectors` run only over the Noise transport; `voice list` prints the saved catalog, and its first run and `--refresh` read Muse over the Noise transport. With `--transport browser`, these commands exit 2 with nothing sent.
  - **Browser transport only:** `image i2i`, `video i2v`, `video r2v`, `chat send`, `credits`, `settings show`, `settings set` and `auth login` run only over the browser transport (visible Chromium for `auth login`, which also checks cookies over HTTPS; headless Chromium for the rest). With `--transport noise`, these commands exit 2 with nothing sent.
  - **Both transports:** `voice tts`, `image t2i` and `video t2v` use the browser by default. [Generation over Noise](docs/USAGE.md#generating-without-a-browser) requires a readable history and rejects `--cost`. Live support of video over Noise is unverified. `auth status` runs on either: with `--transport auto` (the default), it tries the Noise transport first and falls back to the browser only when Noise fails before anything is sent (`network` or `protocol-changed`). An explicit `--transport` never falls back.
  - **Local-only commands:** `search` without `--live`, `chat list --cached`, `chat show --cached` and `chat media --list --cached` read only the local cache and refuse an explicit `--transport noise` or `--transport browser` with exit 2. `feed show`, `history`, `config`, `telemetry` and `docs` read only local files and ignore `--transport`.
  - When Muse's service replies in an unexpected form, a Noise command exits 43 with `protocol-changed`.
- **Workaround:** use `--transport auto` (the default).

### A running process can recreate the folder of a logged-out profile

- **Status:** Open
- **Issue:** none

A `musectl mcp run` server, or a long `chat sync`, that runs on a profile while `auth logout`
deletes it can create `profile_<name>/` again, with run history or cached conversations and no
session. It does not record or send a generation for a profile without a saved session. Restart the server after
logging out its profile.

### An MP3 without an `Info` or `Xing` frame count cannot detect a clean frame-boundary cut

- **Status:** Open · **Affected:** `voice tts`
- **Issue:** none
- **Cause:** MP3 streams carry no end-of-file marker. Completeness checks walk whole MPEG 1, 2 and
  2.5 frames and require at least as many frames as an `Info` or `Xing` header states when its
  frame-count flag is set. Without that header, a file truncated cleanly between two frames looks
  the same as a shorter complete file.
- **Workaround:** play or inspect the saved MP3 when the audio seems shorter than expected.

## Mitigated

### The first connection after a pause can be refused

- **Status:** Mitigated · **Affected:** commands over the Noise transport
- **Issue:** none
- **Cause:** not confirmed. Twice on 2026-12-29, after at least 25 minutes without a connection, Muse
  refused the first connection with HTTP status 502 and accepted the next attempt four to five seconds
  later. That the personal Muse computer was still waking is an inference from these observations.
  `musectl` tries again when Muse refuses the connection with HTTP status 502, 503 or
  504, and the problem detail names the last status that refused it. A connection that fails without
  an HTTP status is not tried again.
- **Workaround:** run the command again.

## Resolved

### The main chat read by its id is cached a second time

- **Status:** Resolved in 0.4.0 · **Affected:** `chat show ID`, `chat sync ID`, `chat list --cached`, `search`
- **Issue:** #16
- **Cause:** the cache stored the main chat under `main`, and `chat show` or `chat sync` with its conversation id stored the same messages again under the id.
- **Resolution:** `chat list` and `chat sync --all` record the main chat's conversation id. `chat show ID` and `chat sync ID` with that id then store under `main`, and messages already cached under the id join the main chat.
- **Workaround:** before 0.4.0, read the main chat without an id, or as `main` (`musectl chat show`, `musectl chat sync`); `chat sync --all` already stores it under `main`.

### A speaker turn of punctuation only is accepted

- **Status:** Resolved in 0.2.0 · **Affected:** `voice tts` with `--speaker`
- **Cause:** a turn such as `B: ...` passed the checks and was sent.
- **Resolution:** a speaker turn whose text after the label has no letter or digit is refused with `invalid-input`, naming the line number.

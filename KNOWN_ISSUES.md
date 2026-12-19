# Known Issues

Living list of behaviour that is broken, surprising or limited by design, with workarounds.

> Pair with [CHANGELOG.md](CHANGELOG.md) (what shipped per version) and [DISCLAIMER.md](DISCLAIMER.md) (legal and scope limits).

## Conventions

- **Status: Open**: still happens in the latest release. A workaround is listed where one exists.
- **Status: Mitigated**: a partial fix is in place.
- **Status: Resolved**: fixed in version `X.Y.Z`; the entry is kept for searchability.

---

## Open

### The main chat read by its id is cached a second time

- **Status:** Open · **Affected:** `chat show ID`, `chat sync ID`, `chat list --cached`, `search`
- **Cause:** the cache stores the main chat under `main`. `chat list` reports the main chat with its conversation id, and `chat show` or `chat sync` with that id stores the same messages again under the id. `chat list --cached` then lists the main chat twice, and `search` returns each of its matching messages twice.
- **Workaround:** read the main chat without an id, or as `main` (`musectl chat show`, `musectl chat sync`); `chat sync --all` already stores it under `main`.

### Chat media reads the latest 500 messages

- **Status:** Open · **Affected:** `chat media`
- **Cause:** the command requests at most 500 messages from the conversation history.
- **Workaround:** none; media outside the returned history window is not listed.

### Spaces and podcasts have limited library coverage

- **Status:** Open · **Affected:** `library list --view spaces|podcasts`
- **Cause:** the measured Spaces route returned no items, so populated item details are unknown. No podcast read route with verified item data is available.
- **Workaround:** Spaces can be listed; podcast listing is refused.

### Refusals and exhausted quota have not been observed

- **Status:** Open · **Affected:** every generation command
- **Cause:** what muse.ai shows when it refuses a prompt or runs out of quota has not been observed. Such a run may end as `no-media` (exit 43).
- **Workaround:** read the reply in the muse.ai chat, and check `musectl credits`.

### A shortened chat message can be confused with another tab's prompt

- **Status:** Open · **Affected:** prompts longer than 766 characters when the only candidate row is shortened; another tab's identical or longer prompt can be selected at any length
- **Cause:** OKF-007 measured a 766-character message shown in full; longer messages and their display are unknown. For longer prompts, one shortened candidate row can be mistaken for this run, and its result can be saved successfully with exit 0, so the command gives no prompt to check. A full prompt match is selected even when other candidates exist; when there is no full match, the shortened-row fallback is used only for a single candidate. If another tab's identical prompt, or a longer prompt containing this prompt, lands first, that row is selected.
- **Workaround:** check the muse.ai chat after each command with a prompt longer than 766 characters.

### A dropped attachment is reported as `page-changed`

- **Status:** Open · **Affected:** commands that attach pictures
- **Cause:** the likely cause is the upload, but the problem type names the page.
- **Workaround:** run the command again.

### A browser crash during attachment or typing is reported as `page-changed`

- **Status:** Open · **Affected:** every generation command
- **Cause:** a crash while files attach or the box is filled is reported as `page-changed`, which is not retryable.
- **Workaround:** check the muse.ai chat, then run the command again.

### A reply without the requested media and without text waits out the deadline

- **Status:** Open · **Affected:** every generation command
- **Cause:** `no-media` is reported when Muse answers with text. A reply holding only media of another kind ends as `generation-timeout`.
- **Workaround:** read the reply in the muse.ai chat.

### Markdown in prompts is only partly measured

- **Status:** Open · **Affected:** image and video prompts
- **Cause:** the effect of markdown was measured for emphasis and backticks only. How links and HTML entities show in a chat message is not measured, so image and video prompts with a markdown link or an HTML entity are refused before anything is sent.
- **Workaround:** write prompts as plain text.

### A picture muse.ai does not accept ends as `generation-timeout`

- **Status:** Open · **Affected:** `image i2i`, `video i2v`, `video r2v`
- **Cause:** observed with a 1x1 pixel PNG reference: no reply or result followed, and the command waited for its full deadline with weekly usage unchanged. The two prompts looked up in the chat were not there. The likely cause is the picture; other unsuitable pictures are not measured.
- **Workaround:** check the muse.ai chat; if the prompt is not there, use another picture.

### The muse.ai page can change at any time

- **Status:** Open, by design · **Affected:** every command that reaches muse.ai
- **Cause:** the tool drives a page it does not control. When the page is not as expected, commands fail with exit 43 rather than guess. A renamed chat box reads as a missing session and exits 3.
- **Workaround:** none until a release follows the change.

### Browser controls depend on the page structure

- **Status:** Open · **Affected:** browser generation and `credits`
- **Cause:** the saved page captures cover the composer and media controls. The public
  scripts define the [control identifiers](docs/okf/007-chat-turn-markers.md#control-identifiers)
  used in local tests with Spanish and Japanese labels. Their placement on signed-in
  submit, stop, attachment and settings controls remains unverified.

### Each command runs on one transport

- **Status:** Open · **Affected:** `--transport` and `MUSECTL_TRANSPORT`
- **Cause:** the Noise transport implements the reads, and the browser implements generation.
  - `chat list`, `chat show`, `chat sync`, `chat media`, `library list`, `library get`, `files ls`, `files get` and `feed sync` run only over Noise. With `--transport browser` they exit 2 with nothing sent.
  - `voice`, `image`, `video`, `credits` and `auth login` require the browser. Sign-in also verifies cookies over HTTPS. With `--transport noise` these commands exit 2 with nothing sent.
  - `auth status` runs on either.
  - `search`, `chat list --cached`, `chat show --cached` and `chat media --list --cached` read only the local cache. They refuse an explicit `--transport noise` or `--transport browser` with exit 2.
  - `feed show`, `history`, `config`, `telemetry` and `docs` read only local files and ignore `--transport`.
  - When Muse's service replies in an unexpected form, a Noise command exits 43 with `protocol-changed`.
- **Workaround:** use `--transport auto` (the default).

### A running process can recreate the folder of a logged-out profile

A `musectl mcp run` server, or a long `chat sync`, that runs on a profile while `auth logout`
deletes it can create `profile_<name>/` again, with run history or cached conversations and no
session. It does not record or send a generation for a profile without a saved session. Restart the server after
logging out its profile.

## Mitigated

None.

## Resolved

### A speaker turn of punctuation only is accepted

- **Status:** Resolved in 0.2.0 · **Affected:** `voice tts` with `--speaker`
- **Cause:** a turn such as `B: ...` passed the checks and was sent.
- **Resolution:** a speaker turn whose text after the label has no letter or digit is refused with `invalid-input`, naming the line number.

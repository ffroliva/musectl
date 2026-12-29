# Live validation plan

This plan closes the verification gaps that the
[live verification summary](LIVE_VERIFICATION.md) and the
[capability summary](CAPABILITIES.md) record. It is a plan, not a result:
nothing in it has run until a dated live record says so, and no step is
described as passed before it is executed. Each run is pinned to one release
source or one published package version, named before the run starts.

## Rules for every run

- **Authorization first.** A person with the account authorizes the run, its
  platform, its client paths and its generation count before anything signs
  in or spends quota. A plan, a schedule or a previous run is not that
  authorization.
- **Fresh, user-led sign-in.** The run starts from an isolated
  `MUSECTL_HOME` with no copied session, and the person signs in at the
  browser window. A reused session is recorded as a reused session and does
  not close the sign-in gap.
- **Quota before and after.** `musectl credits --json` runs before the first
  generation and after the last one. The record keeps `plan`, `percent_used`,
  `resets_at` and the additional-token label exactly as printed, or states
  that a reading failed. The 0.5.0 run did not record quota; a run that
  repeats that omission does not close the quota gap.
- **Never re-send after ambiguity.** A timeout, a busy refusal after sending,
  or any result that may follow a sent prompt ends that case. The chat and
  `musectl history` are checked and recorded; the prompt is not sent again in
  the same run, and no automatic retry is added to make a case pass.
- **Playable output, not a file name.** A generation case passes only when the
  saved file opens and plays or displays: duration, dimensions and codecs for
  video, duration for speech, dimensions and format for images. A zero-byte,
  truncated or unplayable file is a failure with its size recorded.
- **Failures stay in the record.** First-pass failures, skips and not-run
  cases are recorded beside the passes, as the existing records do. A later
  pass names the run that produced it and does not erase the first result.

## Cases

### 1. Release-source sign-in

On the pinned release source, with an isolated home: `musectl auth login` by
a person, then `musectl auth status` and `musectl credits --json`. This
closes the 0.5.0 gap in which sign-in ran on the development source and was
skipped on the release source. Record whether the account could be read after
the session was saved; the 0.5.0 development run saved the session and then
failed that read with `network`.

### 2. Text-to-video with playable output

One `musectl video t2v` case on the pinned source, with quota read before and
after. This is the case that timed out after 1,200 s on the 0.5.0 release
source with no MP4 saved, after passing on the development source the same
day. Pass requires a playable MP4 with recorded duration, dimensions, codecs
and byte size. A timeout is recorded once and not retried.

### 3. Claude Code opt-in behaviour

In a temporary client configuration, in this order:

1. Register the read-only entry from [Claude Code](CLAUDE_CODE.md) and list
   the tools: exactly the 12 read-only tools, no generation tool.
2. Call `musectl_get_credits` and `musectl_docs`; neither spends quota.
3. Add `MUSECTL_MCP_SPEND=true`, restart the client, and list the tools
   again: the same 12 plus the three generation tools.
4. Only with separate authorization for the spend, make one generation call
   and check the saved file as above, with quota read before and after.
5. Repeat the listing with `--no-spend` and with `--no-content-reads` to show
   the generation tools and the seven content-read tools absent.

Registration with generation off was verified on 2026-12-28; steps 3 to 5 are
the unverified part.

### 4. Codex opt-in behaviour

The same five steps through the entry in [Codex](CODEX.md): setup command,
read-only listing, read-only calls, the `config.toml` opt-in, one authorized
generation, and the `--no-spend` and `--no-content-reads` listings. The Codex
plugin path is a separate case: it passes only when the record shows which
server the plugin started and which tools it offered, because no current
record shows that the `config.toml` opt-in reaches the plugin's server.

### 5. macOS and Linux live operation

When a person with an account authorizes it and a machine is available, the
sign-in, credits, one read and one authorized generation run on macOS and on
Linux, each from an isolated home, with quota before and after. Until then
both platforms stay CI-offline-only, as [First run](FIRST_RUN.md) records; an
installer or wheel success is not a live result.

## Evidence template

Each run appends a dated section to the release's live record with:

| Field | Recorded value |
|---|---|
| Source | Release tag or package version, and how it was installed |
| Platform and plan | Operating system, Python version, Muse plan |
| Sign-in | Fresh and user-led, or reused session, stated plainly |
| Quota | `percent_used` and reset time before and after, or the failure |
| Cases | Each case once: passed, failed first, skipped or not run, with seconds |
| Output | File format, bytes, duration and dimensions where they apply |
| Client paths | Tool counts before and after each opt-in, client name and version |
| Ambiguity | Any prompt whose outcome was uncertain, and the chat/history check |

A gap closes only when its case appears in such a record as executed. The
[capability summary](CAPABILITIES.md) is then regenerated, and the summary
table is updated in the same change.

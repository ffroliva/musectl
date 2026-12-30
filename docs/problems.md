# Error envelope reference

Every failure musectl reports is an RFC 9457 problem object. Each `type` is a link to its
entry on this page.

With `--json` the object is printed on stdout inside an envelope:

```json
{"status": "fail", "error": {"type": "https://github.com/ffroliva/musectl/blob/main/docs/problems.md#not-logged-in", "title": "Not logged in to Muse", "status": 401, "detail": "no saved Muse session", "retryable": false, "remediation": "Run `musectl auth login`.", "exit_code": 3, "docs": "musectl docs not-logged-in"}}
```

Without `--json` the bare problem object goes to stderr. A mistyped command line is the
exception: without `--json` it is reported as usage text, with a suggested command.

An [MCP](MCP.md) tool that fails returns the same envelope as its result, marked as an error.

## Members

| Member | Type | Meaning |
|---|---|---|
| `type` | string | URL of the entry below; the part after `#` names the type |
| `title` | string | Short, fixed text for the type |
| `status` | integer | HTTP-style status of the type |
| `detail` | string | What happened this time |
| `retryable` | boolean | True only when the same command may simply be run again |
| `remediation` | string | What to do next |
| `exit_code` | integer | The exit code of the process |
| `docs` | string | The command that prints the entry below, offline |

musectl never resends a prompt by itself, and no failure that follows sending is
`retryable`.

## Every `type`

| Type | Exit | Status | `retryable` | Was the prompt sent? |
|---|---|---|---|---|
| [`invalid-input`](#invalid-input) | 2 | 400 | false | No |
| [`not-logged-in`](#not-logged-in) | 3 | 401 | false | No |
| [`busy`](#busy) | 11 | 409 | true | No |
| [`login-timeout`](#login-timeout) | 12 | 408 | true | No |
| [`network`](#network) | 42 | 503 | true | No |
| [`rate-limited`](#rate-limited) | 42 | 429 | true | No |
| [`page-changed`](#page-changed) | 43 | 502 | false | No |
| [`usage-unavailable`](#usage-unavailable) | 43 | 502 | true | No |
| [`submit-unconfirmed`](#submit-unconfirmed) | 44 | 504 | false | Perhaps |
| [`ambiguous-result`](#ambiguous-result) | 44 | 409 | false | Yes |
| [`generation-timeout`](#generation-timeout) | 44 | 504 | false | Yes |
| [`no-media`](#no-media) | 43 | 502 | false | Yes |
| [`quota-exhausted`](#quota-exhausted) | 47 | 429 | false | Yes, unless `detail` says that nothing was sent |
| [`capture-failed`](#capture-failed) | 43 | 502 | false | Yes |
| [`output-mismatch`](#output-mismatch) | 43 | 502 | false | Yes |
| [`browser-unavailable`](#browser-unavailable) | 24 | 500 | false | No |
| [`interrupted`](#interrupted) | 130 | 499 | false | Perhaps |
| [`unexpected`](#unexpected) | 1 | 500 | false | Unknown |
| [`duplicate-prompt`](#duplicate-prompt) | 2 | 409 | false | Perhaps |
| [`spend-limit`](#spend-limit) | 2 | 429 | false | No |
| [`protocol-changed`](#protocol-changed) | 43 | 502 | false | No |
| [`not-found`](#not-found) | 2 | 404 | false | No |
| [`write-unconfirmed`](#write-unconfirmed) | 44 | 504 | false | Perhaps |
| [`timings-unmatched`](#timings-unmatched) | 43 | 502 | false | Yes |
| [`timings-failed`](#timings-failed) | 43 | 500 | false | Yes |
| [`timings-model-download`](#timings-model-download) | 42 | 503 | true | No |
| [`timings-unavailable`](#timings-unavailable) | 2 | 400 | false | No |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | Unexpected error |
| 2 | Wrong command line or invalid input; nothing was sent |
| 3 | Not logged in |
| 11 | Something else is using musectl or the chat |
| 12 | Sign-in not completed in time |
| 24 | The browser could not be started |
| 42 | Muse could not be reached, limited the requests, or an upload did not finish |
| 43 | Muse's page, service reply or result was not as expected |
| 44 | Timeout, unconfirmed submission or ambiguous result. Check the chat. |
| 47 | A generation limit of muse.ai is reached |
| 130 | Interrupted (`Ctrl+C`); if generating, check the chat before retrying |

## invalid-input
**Exit:** 2. The command line or the request was refused before anything was sent. For a
request that fails validation, `detail` lists every problem found. It is also reported when the
musectl home folder cannot be created or made private to the current user, for example because
it belongs to another user; set `MUSECTL_HOME` to a folder that user owns. `mcp setup` reports
it for a client configuration that cannot be read, parsed or written; that file is left
unchanged. A generation whose run cannot be recorded in the history is refused with it as well.
[Generation over Noise](USAGE.md#generating-without-a-browser) is also refused with it when
`MUSECTL_HISTORY` is `off`, when the history cannot be read, and with `--cost`, `--chat new` or
attached pictures. The detail of a history that cannot be read names no path.

## not-logged-in
**Exit:** 3. There is no saved session, it cannot be read, the chat box did not appear, or
muse.ai answered the page load with HTTP status 401 or 403. Such a load is refused even when the
page shows the chat; nothing is sent. `auth login` is the exception: it keeps waiting for sign-in.
Over the Noise transport, which opens no page, `auth status` reports `the saved Muse session is
missing, cannot be read, or is no longer accepted`.
`auth login` also reports it when sign-in left no cookie and no origin storage of muse.ai; it
then saves nothing and keeps an earlier saved session as it was. A
missing chat box usually means an expired session, and can also mean that the page loaded too
slowly or that muse.ai changed its page. Run `musectl auth login`; if the problem stays, check
the muse.ai page.

## busy
**Exit:** 11. Another `musectl` generation holds the lock, or the muse.ai chat is still
working on an earlier request. Nothing was sent. `chat delete` also reports it when Muse answers that a reply
in the chat is still running; the chat was not deleted. `auth logout` also reports it when the session or
login profile cannot be removed, for example while its browser is still open. `telemetry on`
reports it when another `musectl` process holds `telemetry.db`; it then changes nothing.

## login-timeout
**Exit:** 12. Muse did not confirm the sign-in cookies in time, or the sign-in window
closed first. A visible chat alone does not confirm sign-in.

## network
**Exit:** 42. muse.ai could not be opened, it answered the page load of a generation command, of
`credits`, of `settings` or of `auth status` over the browser with an HTTP 5xx status, or the upload of the
attached files did not finish (too slow, or the browser failed while it ran); nothing was sent. Over the Noise transport, a read
that Muse still answered with HTTP status 503 after the retries also ends with this problem. So does a
read whose answer is not complete within 60 seconds, plus one second for each 32 KiB received; it is not
repeated. So does a connection that Muse refuses with HTTP status 502, 503 or 504: before each new
attempt `musectl` repeats the four HTTPS requests that prepare a connection, among them the one that
wakes the Muse computer. There are at most three attempts in all, none of which starts later than 20
seconds after the first. The detail then names the HTTP status and says that the Muse computer may still be
waking; run the command again.

## rate-limited
**Exit:** 42. muse.ai answered with HTTP status 429 the page load of a generation command, of
`credits`, of `settings`, of `auth status` over the browser or of `auth login`, or the `auth login` sign-in check;
nothing is sent, even when the page shows the chat. `credits` also reports it when a Settings
request is answered with 429 and no usage figures arrive. Over the Noise transport, Muse answered
sign-in, the opening of the connection or a read with HTTP status 429, or the command used up its
budget of 500 requests (each MCP tool call has its own budget). A Noise request answered with 429
is not retried, the next Noise request of the same command or MCP server waits at least 2 seconds,
and `auth status` does not turn to the browser. When this happens during `chat sync --all`, the
command stops, keeps the conversations already saved, reports how many are left and exits 0.
During a `chat media` download it stops the same way, keeps the files already saved, lists the
files not yet tried in `remaining` and exits 0. Wait a few minutes, then run the command again. A
read still answered with 503 after three retries spaced 2, 5 and 15 seconds apart is
[`network`](#network) instead.

## page-changed
**Exit:** 43. An element musectl needs was not on the page, or the page stopped responding,
before anything was sent. A dropped attachment and a browser crash while files attach or the
message box is filled are also reported this way. Generation stops with this problem
if the driver cannot identify a single enabled submit control for a text prompt.
`settings show` reports it when no section of the Settings dialog can be read, and `settings set`
when the present value or its control cannot be identified; nothing is changed then.

## usage-unavailable
**Exit:** 43. The Settings menu did not open, no response carried the usage record, or the
response had an unexpected shape. See
[OKF-006](okf/006-usage-and-token-balance.md) for the expected response.

## submit-unconfirmed
**Exit:** 44. The prompt may have been sent, but the browser failed or the chat did
not confirm a unique full match before the deadline. A shortened row alone or two
matching rows cannot confirm the prompt. This also applies when Markdown rendering removes
literal characters from the message. The CLI and MCP tools report failure without
saving the result. Quota may have been spent. Check the chat before submitting again.

## ambiguous-result
**Exit:** 44. The chat confirmed the prompt, but the result could no longer be linked
to that turn. The CLI and MCP tools discard the media. Quota may have been spent.
Check the muse.ai chat before running again.

## generation-timeout
**Exit:** 44. The prompt was accepted and no result arrived before the deadline. Muse may
still produce it in the chat. Check the muse.ai chat before running again; list or recover the result with `musectl chat media --list --since 2026-01-01T00:00:00+00:00`.

## no-media
**Exit:** 43. Muse answered without the requested media; `detail` carries the start of the
reply, with links replaced by `[link]`. The prompt was sent, and musectl does not send it again.
After such a reply the generation command reads the usage once, in the page already open, and
appends the quota status to `detail`; `--cost` then reads the usage again, as it does after any run. A used-up quota is
[`quota-exhausted`](#quota-exhausted) instead. A usage read that fails leaves `no-media` with no
status. With `--transport noise`, speech and image generation skip the usage read after a
text reply. In that case a used-up quota can appear as `no-media`. Video generation over
Noise waits for the clip and can end as [`generation-timeout`](#generation-timeout).

Muse may have refused the prompt, or the quota may be used up. A refusal has no type of its own,
because Muse words each one itself, with no marker in the page
([OKF-011](okf/011-media-limits-and-refusals.md)). A limited or locked account has not been
observed; its handling is tested only on a local page, as are the page loads refused with HTTP
status 401, 403 or 429. Read the reply and check `musectl credits`
before running again.

## quota-exhausted
**Exit:** 47. A limit is reached. Usually Muse answered without the requested media; this has two
sources.

The first is the notice muse.ai shows for a media limit, such as the weekly video limit. `detail`
names the limit. The notice gives no reset time, and `musectl credits` does not show the limit
([OKF-011](okf/011-media-limits-and-refusals.md)).

The second is the plan's weekly quota: the usage read that follows a text reply showed
at least 100 % of the weekly quota used with a quota status other than `SUFFICIENT`. `detail`
names the percentage, the status and the reset time. It leaves out Muse's reply, which is in the
chat. The prompt was sent, and musectl does not send it again. 100 % alone is not enough: a
top-up balance keeps generation going with the status `SUFFICIENT`
([OKF-008](okf/008-image-and-video-results.md)). What muse.ai shows when the plan quota runs
out has not been observed: this second handling is tested only on a local page with invented replies and an
invented status.

With the same proof a run is refused before anything is sent. For
[generation over Noise](USAGE.md#generating-without-a-browser), a recorded quota refusal
of any media kind blocks speech, images and video, each until the same profile records a later
success of that kind. After the limit resets, that success needs `--transport browser`, and so
Chromium. The check reads local history, does not open the browser and does not know the
current quota or its reset time.

With the browser transport, usage is read
first with `--cost`, and when the last run in the history ended with `quota-exhausted`. Any other
run is sent without a reading, which would add about 8 s to it. A reading
that does not prove the quota used up never holds a run back, nor does one that fails, except with
`--cost`, which needs the value. After a media limit the plan quota has room,
so the next run is sent.

## capture-failed
**Exit:** 43. Muse produced the result, but it could not be read from the page, written to disk
(a partial file may remain), or verified on read-back because the saved file differs from the
downloaded bytes (the saved file is kept). For `video t2v` over Noise, a failed MP4 structure
check also produces this error before any file is written. Check the muse.ai chat before running again.
The command `musectl chat media --since 2026-01-01T00:00:00+00:00` retrieves available
media without sending another prompt.

For a browser generation without `--json`, an interactive terminal also shows a manual
Noise command on standard error. When the request and run record agree on the main chat,
`musectl --transport noise chat media --list --type video` lists matching clips from the
latest 500 messages at most. Speech and image hints use `audio` and `image` respectively.
For other or uncertain targets, `musectl --transport noise chat list` lists 20 conversations
by default (maximum 200). Neither command downloads media or identifies a unique result.

The user repeats any `--env-file` and `--profile` options supplied for generation.
The hint omits their values. The manual read may require consent and can update the local
transcript cache under the selected history policy. The hint runs no command and adds
nothing to JSON, redirected errors, MCP or Noise failures. Live recovery is unverified.

## output-mismatch
**Exit:** 43. The result was saved, but it is not what was asked for: another file type, an
incomplete file, or another aspect ratio. A file with a different requested suffix is saved under
the suffix of its detected format, and an incomplete file keeps its detected format and suffix.
`detail` names the saved file. For `video t2v` over Noise, a failed MP4 structure check instead
produces [`capture-failed`](#capture-failed) with no saved file.

## browser-unavailable
**Exit:** 24. Chromium could not be started or did not give a usable page. Install it with
`uvx --from playwright==1.65.3 playwright install chromium`. `auth login` also needs a display.
If Chromium is installed, close other browser windows opened by musectl: a profile in use
also ends here.

## interrupted
**Exit:** 130. The command was interrupted (`Ctrl+C`) before it finished. If the command changes
something in Muse, the change may have been applied; check it before running again, a task with `musectl tasks list` or a chat with `musectl chat list`. If the command was a
generation, the prompt may have been sent; check the muse.ai chat, or list the result with `musectl chat media --list --since 2026-01-01T00:00:00+00:00`, before running again.

## unexpected
**Exit:** 1. A failure musectl does not classify. `detail` names the error class only, so
that no session URL is printed.

## duplicate-prompt
**Exit:** 2. A recent run for the same media (speech, image or video) with the same prompt may have
reached the muse.ai chat, from this profile or another profile that holds, or may hold, the same account. On the command line, this triggers for runs within 15 minutes whose outcome is uncertain
(still running, interrupted, or a failure not marked as nothing sent where no file was saved), and
`detail` names the run id and the matching `musectl history show` command (for example
`musectl history show 12`, with `--profile NAME` for a run of another profile); a run that succeeded is not refused on the command line. Check the
muse.ai chat and `musectl history list` before deciding whether to submit a new request. A person can
permit another submission, with `--repeat` on the command line or by telling an agent to pass
`repeat: true` to the MCP tool. An agent does not decide that by itself.

## spend-limit
**Exit:** 2. A limit that a person set refused the run before anything was sent. Only that person
changes it; an agent reports the refusal and stops. The limit is one of these:

- `MUSECTL_NO_SPEND` is on. It is switched off by unsetting it or setting it to `false`.
- The account has reached `MUSECTL_MAX_GENERATIONS` in the last 24 hours. Earlier runs leave the
  window with time, or the person raises or unsets the setting.
- The MCP server process has reached its own `--max-generations`. The person restarts it, with a
  new limit if needed.

## protocol-changed
**Exit:** 43. Muse's service replied in an unexpected form. No prompt was sent: after a prompt is sent, such a reply ends the run under another type. Report this with the detail; `auth status` still runs with `--transport browser`, while the reads that only the Noise transport offers exit 2 under it.

## not-found
**Exit:** 2. The conversation, file or item does not exist. If the command named an id, check it with the matching `list` command: `musectl chat list` for a conversation, also one named with `--chat`, `musectl goals list`, `musectl tasks list` or `musectl connectors list`; if the detail names HTTP status 501, the account may not have this feature; otherwise Muse may have moved a route, so report this with the detail.

## write-unconfirmed
**Exit:** 44. Muse did not confirm the change. The change may have been applied. Check it before running again: `musectl settings show` for an account setting, `musectl tasks list` for a task, `musectl chat list` for a chat, or the muse.ai Library for a file.
`settings set` reports it when a new browser does not show the new value; it never clicks again.
`tasks pause` and `tasks resume` report it when the task list read after the change does not show the wanted
state, or cannot be read; they never send the change again.
`chat delete` reports it when the chat list read afterwards does not prove the deletion; it keeps the local
copy and never sends the deletion again.

## timings-unmatched
**Exit:** 43. The audio was saved, but fewer than half of the script's words matched the
recognised words, so no timings are written. Scripts in languages written without spaces between
words, such as Chinese or Japanese, have one token for a whole sentence and cannot be matched.
`detail` names the saved audio file. The generation record remains `ok`. No command aligns a saved
file again; another run of `voice tts` sends the prompt again and spends quota.

## timings-failed
**Exit:** 43. The audio was saved, but the timings could not be made: the recogniser or one of
its libraries failed, or the sidecar could not be written. `detail` names the saved audio file.
The generation record remains `ok`, and nothing is sent again.

## timings-model-download
**Exit:** 42. `voice timings-model` could not download a file of the model, or the file did not
have its pinned size and SHA-256. No partial file is kept. Run the command again.

## timings-unavailable
**Exit:** 2. The optional `musectl[timings]` extra does not load, or a file of the pinned model is
missing or has the wrong size. Install the extra and run `musectl voice timings-model`. Nothing
was sent.

## update-failed
**Exit:** 1. `musectl update` did not leave a newer, working copy: `uv` failed, or the upgraded
copy does not start. A running `musectl`, an MCP server included, can hold files that `uv` must
replace. Close them and repeat the `uv tool install` command of this copy with `--reinstall`, extras such
as `musectl[timings]` included.

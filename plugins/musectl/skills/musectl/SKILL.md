---
name: musectl
description: Use when asked to make speech, an image or a video with Meta Muse, to check the Muse sign-in or credits, or to read musectl's run history, either through the musectl MCP tools or in a terminal with the `musectl` command (installed with `uv tool install musectl` or `pip install musectl`, or run with `uvx musectl`), which takes `--json` on every generation.
---

# musectl

The musectl MCP server drives the muse.ai chat in a headless browser. Its tools are named
`musectl_*`; each returns the object that the matching command prints with `--json`.
The same work runs from a terminal with the `musectl` command; see [In a terminal](#in-a-terminal).

## Before generating

1. Call `musectl_auth_status`. If it fails with `not-logged-in`, ask the person to run
   `uvx musectl auth login` in a terminal and finish signing in in the browser window it
   opens. No tool signs in.
2. If a tool fails with `browser-unavailable`, ask the person to run
   `uvx --from playwright==1.65.3 playwright install chromium` in a terminal.
3. Call `musectl_get_credits` when the person asks what is left.

## Generating

- `musectl_voice_tts`, `musectl_generate_image` and `musectl_generate_video` spend the
  person's Muse quota. Call them only when asked to make media.
- Files are written under the server's output folder. Give `out_file` or `out_dir` relative to
  it.
- Never call a generation tool again with the same prompt after a timeout or an unconfirmed
  submit. Check `musectl_history` and ask the person to look at the muse.ai chat first. Pass
  `repeat: true` only when the person asks for a new generation of the same prompt.

## Reading

- `musectl_docs` with a `topic` or a `search` term answers questions about musectl.
- `musectl_list_voices` lists the voices for speech.
- `musectl_history` lists recent runs, with `failed_only` for failures.

A failure returns `{"status": "fail", "error": {...}}`; the `remediation` field says what to do.

## In a terminal

The rules above apply unchanged: sign in and generation spend the same quota, and a prompt is
never sent again after a timeout or an unconfirmed submit.

- Install with `uv tool install musectl` or `pip install musectl`, or run without installing
  with `uvx musectl`. Then download the browser once:
  `uvx --from playwright==1.65.3 playwright install chromium`.
- `musectl auth status` checks the sign-in; `musectl auth login` signs in through a browser
  window and needs the person.
- Generation commands: `musectl voice tts`, `musectl image t2i`, `musectl image i2i`,
  `musectl video t2v`, `musectl video i2v` and `musectl video r2v`. `musectl <command> --help`
  shows each one's options.
- Add `--json` to print one JSON object. A success reports the saved file:
  `{"status": "ok", "path": "...", "bytes": 0, "format": "...", "elapsed_seconds": 0.0}`.
- A failure is an RFC 9457 problem object,
  `{"status": "fail", "error": {"type", "title", "status", "detail", "retryable", "remediation", "exit_code"}}`,
  and the process exits with that typed `exit_code`: 2 invalid input (nothing was sent),
  3 not logged in, 11 busy, 42 network or rate limit, 43 an unexpected page or reply,
  44 a timeout or an unconfirmed submit (check the chat before retrying), 130 interrupted.
  Without `--json` the problem object goes to stderr.
- `musectl docs problems` lists every problem type and exit code.

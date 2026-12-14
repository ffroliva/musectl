---
name: musectl
description: Use when asked to make speech, an image or a video with Meta Muse, to check the Muse sign-in or credits, or to read musectl's run history, through the musectl MCP tools.
---

# musectl

The musectl MCP server drives the muse.ai chat in a headless browser. Its tools are named
`musectl_*`; each returns the object that the matching command prints with `--json`.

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

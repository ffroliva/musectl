# tools/inspect

Research tools that a user runs by hand, on their own signed-in muse.ai session, to understand what that
session does. They are not part of the `musectl` package: they are excluded from the wheel and the sdist,
and no tool is run by the test suite or by continuous integration. Tests may cover a tool's offline
parts.

## Rules that apply to every tool

- Run by hand only, one tool at a time, on the user's own account.
- A tool that reads writes only shapes: routes, key names and value types. Values, tokens, text and ids stay in
  memory and are never written.
- A tool states in its docstring whether it spends quota. The tools marked "read-only" below do not.
- The saved session is read and never rewritten.
- A tool that opens musectl's own session takes the profile in use: `MUSECTL_PROFILE` or
  `musectl auth use`, else the only profile. With several and none chosen it stops. As any
  `musectl` command does, it first moves a home made before profiles into the `default` profile.

## Tools

| Tool | Reads | Spends quota |
|---|---|---|
| `inspect_traffic.py` | The RPCs the page sends over its encrypted WebSocket, while it visits read-only views | No |
| `inspect_bootstrap.py` | Whether the Hatch bootstrap works over plain HTTPS with the session cookies | No |
| `inspect_reads_http.py` | The HTTP traffic of loading `/` and Settings, whether the usage server action id and deployment id appear in `/` or its chunks, and whether replaying that usage action works over plain HTTPS | No |
| `inspect_media.py` | How media is found over the Noise socket (library and chat history); its `--generate` phase sends one image prompt | Only with `--generate` |
| `inspect_media_page.py` | The composer's attach buttons and the result viewers; sends nothing | No |
| `headless_tts_test.py` | One headless voice generation, with a multi-speaker and an emotion variant | Yes |
| `observe_playwright.py` | One multi-voice turn in headless Chromium and the audio card that follows | Yes |
| `observe_turn.mjs` | A timeline of what the page shows during one turn, in a desktop browser | Yes |

Usage lines are in each file's docstring, for example
`uv run python tools/inspect/inspect_traffic.py --out FINDINGS.json`.

# musectl documentation

`musectl` (short name `mctl`) is an open-source local command-line tool and MCP server that
lets external agents and scripts generate speech, images and video with a consumer Muse
account ([muse.ai](https://muse.ai)). It is not an official Meta API, it needs no Meta
API key, and it does not add MCP tools into Muse: Claude Code, Codex and other MCP clients
call musectl, not the reverse. It drives the muse.ai chat in a headless browser with the
account of the person running it, and a change to the muse.ai page can break it. The
[capability summary](CAPABILITIES.md) names the current stable release, the development
version these pages are published from, and what is verified for each.

| Doc | Purpose | Read when... |
|---|---|---|
| [Usage](USAGE.md) | Every command, flag, output and exit code | Running or scripting a command |
| [Recipes](RECIPES.md) | Common jobs, step by step, and what they cost | Starting from a goal, not a command |
| [Authentication](AUTHENTICATION.md) | Sign-in, the saved session, sign-out | Setting up, or after exit code 3 |
| [Configuration](CONFIGURATION.md) | Install, browser, home folder, settings | Installing or moving the session |
| [MCP server](MCP.md) | `musectl mcp run` and its tools for MCP clients | Connecting an assistant or agent |
| [Claude Code](CLAUDE_CODE.md) | Read-only setup, privacy decision and generation opt-in | Connecting Claude Code |
| [Codex](CODEX.md) | Read-only setup, privacy decision and generation opt-in | Connecting Codex |
| [Capability summary](CAPABILITIES.md) | Stable release, canonical IDs, defaults and verification | Checking what a version does |
| [Error envelope](problems.md) | Problem types and exit codes | Handling a failure |
| [Architecture](ARCHITECTURE.md) | Layers, the path of a generation, testing | Changing the code |
| [Security](SECURITY.md) | Threat model and secrets | Deciding whether and where to run it |
| [Privacy](PRIVACY.md) | Local storage, network traffic, history controls and website privacy | Checking what is stored or sent |
| [Engine rules](ENGINE_RULES.md) | The operating rules, their tests and their gaps | Checking a change against them |
| [Development](DEVELOPMENT.md) | Tests, checks, documentation build | Contributing |
| [Testing](TESTING.md) | Test tiers, end-to-end and live release gates | Verifying changes or releases |
| [Live verification summary](LIVE_VERIFICATION.md) | Every live release run, failure and gap in one table | Comparing what has been proven across releases |
| [Live verification v0.5.0](LIVE_VERIFICATION_v0.5.0.md) | What was measured against muse.ai for 0.5.0 | Judging what is proven |
| [Live verification v0.4.0](LIVE_VERIFICATION_v0.4.0.md) | What was measured against muse.ai for 0.4.0 | Judging what is proven |
| [Live verification v0.3.0](LIVE_VERIFICATION_v0.3.0.md) | What was measured against muse.ai for 0.3.0 | Judging what is proven |
| [Live verification v0.2.0](LIVE_VERIFICATION_v0.2.0.md) | What was measured against muse.ai | Judging what is proven |
| [First run](FIRST_RUN.md) | What has been run on macOS and Linux | Installing on a platform other than Windows |
| [Live validation plan](LIVE_VALIDATION_PLAN.md) | How the unverified paths get closed | Planning a live run |
| [Search and AI-answer evaluation](GEO_EVALUATION.md) | Fixed queries and retrieval, identity and recommendation metrics | Judging discoverability claims |
| [Alternatives](ALTERNATIVES.md) | Neutral comparison with muse-cli, muse2api, muse4ai and Meta Model API | Deciding which Muse tool fits the job |
| [Voice list](reference/voice-list.md) | Voices for `voice tts` | Choosing a voice |
| [Voices](VOICES.md) | Voice suggestions, commands and dialogue pairings | Choosing or pairing voices |
| [Knowledge notes](okf/index.md) | How muse.ai behaves, as observed | The page changed, or a detail is in doubt |

The top-level pages and the voice list are available offline (the `okf/` notes are not shipped):

```sh
musectl docs
musectl docs usage
```

## Topic shortcuts

| Question | Page |
|---|---|
| How do I install it? | [Configuration](CONFIGURATION.md#install) |
| How do I sign in? | [Authentication](AUTHENTICATION.md#commands) |
| How do I make a two-voice clip? | [Usage](USAGE.md#musectl-voice-tts) |
| How long is a video? | [Usage](USAGE.md#musectl-video-t2v) |
| Where is my session stored? | [Authentication](AUTHENTICATION.md#session-storage) |
| Is it safe to retry? | [Error envelope](problems.md#members) |
| How much quota does a run use? | [Recipes](RECIPES.md#what-a-run-costs) |
| How is a result matched to its prompt? | [Architecture](ARCHITECTURE.md#matching-the-result-to-the-turn) |

## Documentation governance

- Each subject has one page; other pages link to it.
- A claim about muse.ai rests on a measurement or on the code. No documentation claims a
  behaviour that no test or live record covers; anything else is stated as unknown. See
  [Testing](TESTING.md).
- Observations of the live site are recorded in the [knowledge notes](okf/index.md).
- A change to a command, flag, problem type or file layout updates its page in the same
  change. `tests/docs/` checks links, problem types, the command reference, the version and
  the command examples.
- Problem type URLs point at [problems.md](problems.md): the file path and its type headings
  stay as they are.

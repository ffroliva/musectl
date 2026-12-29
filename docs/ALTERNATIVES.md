# Alternatives

Several tools automate Meta Muse (`muse.ai`) or call Meta's hosted Muse models directly.
Every external row below summarizes facts read on **2026-12-28** from each project's own page.
Capabilities that a project's page does not mention are marked **not documented**, not absent.

## Comparison

| Project | Official? | Access and transport | Interfaces | Speech / TTS | Images and video | Accounts and concurrency | Documented platforms | Pricing (as of 2026-12-28) |
|---|---|---|---|---|---|---|---|---|
| **musectl 0.5.0** ([GitHub](https://github.com/ffroliva/musectl), [live record](LIVE_VERIFICATION_v0.5.0.md), [capability summary](CAPABILITIES.md)) | No (MIT) | Consumer muse.ai session; headless Chromium for generation, Noise-XX WebSocket for reads | CLI (`musectl`, `mctl`) with `--json` and RFC 9457 errors; stdio MCP server (15 tools, generation off until `MUSECTL_MCP_SPEND` is set) | Single- and multi-speaker MP3 (`voice tts`), custom voices, `--timings` | `image t2i` / `i2i` (WebP); `video t2v` / `i2v` / `r2v` (MP4); chat, library, files, feed, credits, settings | Local profiles (`--profile`); one generation at a time per home; no automatic retry | Windows 11 live-verified; macOS and Linux CI offline only | Free (MIT); uses the user's own muse.ai account quota |
| **muse-cli** ([GitHub](https://github.com/nikships/muse-cli)) | No (MIT) | Consumer muse.ai session; direct HTTPS auth and Noise-XX WebSocket, no browser needed | CLI with JSON output, OpenTUI full-screen app (optional Bun), plain chat, `raw` access to 457 gateway methods, agent skill; MCP server not documented | Voice catalog (`voices`, `voice`) and optional WebRTC live voice calls (`muse-cli[voice]`); standalone TTS voiceover not documented | Chat, side chats, feed, goals, ideas, tasks, spaces, connectors, mail, file listing and download (`send ... --download`); structured image/video generation flags not documented | Terminal client; use of several accounts not documented | macOS, Linux, WSL, Windows | Free (MIT); uses the user's own muse.ai account |
| **muse2api** ([GitHub](https://github.com/czg86389-hub/muse2api)) | No (MIT) | Consumer muse.ai sessions; headless Chromium CDP and Noise WebSocket reuse; Chrome/Tampermonkey cookie import | OpenAI-compatible HTTP API (`/v1/chat/completions`, `/v1/responses`, `/v1/images/generations`, `/v1/images/edits`, `/v1/videos`), Anthropic `/v1/messages`, web admin console; MCP server and standalone CLI not documented | Standalone TTS voiceover not documented | Streaming chat, text-to-image, image edits, text- and image-to-video, video edit and extend (4-30 s, six aspect ratios) | Multi-account pool with LRU rotation, quota-limit failover, per-account HTTP/SOCKS5 proxies, parallel contexts | Docker Compose, Ubuntu/Debian Linux, Windows 10/11; macOS not documented | Free (MIT); uses the user's own muse.ai accounts |
| **muse4ai** ([GitHub](https://github.com/andrew-babo/muse4ai)) | No (MIT, "Not for commercial use") | Consumer muse.ai sessions driven locally by a desktop app | Desktop GUI ("AI employees" with `IDENTITY.md`, `SOUL.md`, `MEMORY.md`, skills, Studio, Queue, Batches, Library), HTTP MCP server (`127.0.0.1:47821/mcp`, 33 tools), REST `/v1` with OpenAPI, `muse4ai` CLI (19 commands) | Standalone TTS voiceover not documented | Task assignment and chat with named employees, image and video generation (chained clips up to 6 steps) | Multiple Muse accounts with per-account proxies, queue and batch runs, scoped keys (`read`, `generate`, `staff`) | Windows 10/11 tested with live Muse; Linux x64 and macOS arm64 builds experimental | Free (MIT); uses the user's own muse.ai accounts |
| **Meta Model API** ([Pricing](https://dev.meta.ai/docs/pricing-rate-limits)) | Yes (Meta) | Official Meta HTTPS API with API keys; Standard mode does not train Meta models on user content | HTTP REST API (Responses, Chat Completions, Messages, Images, Videos, Voice) and official SDKs; MCP server not documented | Muse Voice Transcribe ($0.18/hour) and Muse Realtime Voice ($0.02/minute); standalone MP3 TTS voiceover not documented | Muse Image (`muse-image-2.0`, `muse-image-1.0`), Muse Video (`muse-video-2.0`, 720p with audio, generation, edit, continuation), reasoning models (`muse-wonder-1.0`, `muse-spark-1.3`, `muse-ember-1.1`), SAM 3.1 | Team-scoped rate limits (150 RPM for Muse Image, 20 RPM for Muse Video, 3,000 RPM for text models) | Cross-platform HTTP API | Pay-as-you-go: $0.01/image; $0.08/second generated or input video; $0.18/hour transcription; $0.02/minute realtime voice; Wonder $4.00/$20.00, Spark $1.25/$4.25, Ember 1.1 $0.07/$0.35 per 1M input/output tokens; web search $2.50/1,000 queries |

## When another tool fits better

- **Choose Meta Model API** for team software, commercial products, production workloads, or any
  use that needs official Meta terms, API keys, predictable per-unit billing ($0.01/image,
  $0.08/second of video), or no risk of consumer-account suspension from unofficial automation.
- **Choose `nikships/muse-cli`** to chat with a personal Muse agent in a terminal TUI without
  installing Chromium, to run on macOS or Linux without browser automation, or to manage Muse
  features outside media generation such as goals, ideas, scheduled tasks, spaces, mail,
  connectors, and live WebRTC voice calls.
- **Choose `czg86389-hub/muse2api`** to put an OpenAI- or Anthropic-compatible HTTP endpoint in
  front of existing chat/image/video frontends, or to run concurrent jobs across a pool of
  accounts with per-account proxies and Docker deployment.
- **Choose `andrew-babo/muse4ai`** to work through a desktop GUI with persistent per-account
  employee profiles (`IDENTITY.md`, `SOUL.md`, `MEMORY.md`), a visual queue and batch studio,
  scoped API/MCP permissions, or multi-step chained video workflows. Its page says
  "Not for commercial use".
- **Choose `musectl`** for single-user shell scripts or stdio MCP workflows that generate
  scripted MP3 speech (single- or multi-speaker with optional word timings), WebP images, and
  MP4 video with `--json` output, RFC 9457 problem objects, pre-flight script checks, and
  opt-in MCP spend guards.

## Reproducible musectl examples

These commands are the ones the 0.5.0 live record ran on Windows 11; the record keeps the
per-command results, including the `video t2v` timeout on the release source after a pass
on the development source the same day. They spend the signed-in account's quota, so they
are examples to run deliberately, not checks to run automatically.

```sh
musectl voice tts "The harbour lights came on one after another." --voice Helio --out-file lights.mp3
musectl image t2i "A stone bridge over a quiet river at dawn" --aspect 16:9
musectl video t2v "Waves rolling onto a pebble beach" --aspect 16:9
```

Speech passed as MP3 and `image t2i` passed as WebP 1920x1280 in that record. No example
for another project is given here, because none was run for this comparison; external rows
rest on each project's own page, read on the date above.

## Sources

All external details above were read on 2026-12-28 from:

- `nikships/muse-cli`: <https://github.com/nikships/muse-cli>
- `czg86389-hub/muse2api`: <https://github.com/czg86389-hub/muse2api>
- `andrew-babo/muse4ai`: <https://github.com/andrew-babo/muse4ai>
- Meta Model API pricing and rate limits: <https://dev.meta.ai/docs/pricing-rate-limits>

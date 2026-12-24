---
type: Observation
title: "OKF-002: Muse TTS Parameter Reference"
description: "Observed Meta Muse text to speech parameters and prompt syntax verified empirically against live muse.ai audio generation."
tags: [speech, prompt]
verified:
  - { by: "process:live-observation", at: 2026-12-10 }
  - { by: "process:live-observation", at: 2026-12-23 }
---

# OKF-002: Muse TTS Parameter Reference

**Status:** Verified  
**Date:** 2026-12-10  
**Method:** Direct prompting of Muse agent + empirical audio generation  

## Two internal TTS tools

Muse has two routes, exposed as internal MCP tools:

| Tool | Trigger | Voices | Emotion control |
|---|---|---|---|
| `tts speak` | Single `--voice` | 1 | None — brackets read literally |
| `tts synthesize-script` | `--speaker Name=Voice` | 1+ (one speaker measured on 2026-12-23) | `--speaker-description`, `--turn-description` |

## Common parameters

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `--text` | string | required | The text to speak |
| `--speed` | 1–200 | 100 | 50 = half speed, 150 = 1.5x |
| `--language` | code | `en` | 25 languages (see below) |
| `--format` | string | `mp3` | Output format |
| `--output` | string | — | Filename for saved file |
| `--stream` | flag | — | Stream audio instead of file |
| `--timeout-secs` | int | 120 | HTTP timeout |

### Measured speed

One sentence with the voice Helio, one clip per speed, each in a new chat, on 2026-12-23. The prompt
was `Generate voice audio: --voice "Helio" --speed N --format mp3 --text "..."`:

| `--speed` | Speech | Median pitch |
|---|---|---|
| 100 | 5.70 s | 90 Hz |
| 70 | 8.18 s (5.70 / 0.7 = 8.14) | 91 Hz |

The length follows the speed; the pitch is nearly the same. Other speeds are not measured. No
parameter that sets the pitch is known.

## Single-voice parameters (`tts speak`)

| Parameter | Notes |
|---|---|
| `--voice` | Voice alias or `avocado_v2:xxx` ID |
| `--voice2` | Secondary voice (but see OKF-003 — doesn't switch properly) |
| `--voice-prefix` / `--voice-prefix2` | Speaker labels |

## Multi-speaker parameters (`tts synthesize-script`)

| Parameter | Notes |
|---|---|
| `--speaker Name=Voice` | Repeatable. Maps speaker labels to voices |
| `--speaker-description "Name=text"` | Free-text style for all of a speaker's turns |
| `--turn-description "N=text"` | Free-text style for one turn (1-based) |
| `--chunk-size` | Default 1,200 characters |
| `--concurrency` | Parallel chunk rendering |

## Voice search filters

| Parameter | Values |
|---|---|
| `--gender` | M, F, N |
| `--accent` | Free text (American, British, Australian, etc.) |
| `--tone` | Free text (Warm, Dramatic, Soothing, etc.) |
| `--search` | Words in the voice description |

## Voice catalog

Measured on 2026-12-16 through `GET /api/voice/available-voices`, which the web page uses and
which answers over the Noise transport without spending quota: 1,249 voices, 783 `Masculine`,
465 `Feminine` and 1 `Neutral`. Each voice has an `id`, a `name` (the alias), a `gender`, an
`accent`, a `tone` and a `description`; names are unique. The count recorded on 2026-12-10 by
asking the agent was 1,044.  
Voice IDs start with `avocado_v2:`; the rest is an opaque key, not the name (for example
`avocado_v2:vd2_r8_rep1k_0033_v068_28k_g5k` for Abashed Blossom). Accents are written as a language
and region, such as `English (UK)` (122 voices); the Southern US accent has 60.  
`musectl voice list` reads the catalog; the `docs/reference/voice-list.md` page contains a subset.

The catalog carries no audio preview. Asked on 2026-12-16, the agent reported no pre-recorded
sample per voice: hearing a voice takes one speech generation.

## Supported languages (25)

Arabic, Bengali, Chinese, Dutch, English, French, German, Hebrew, Hindi,
Indonesian, Italian, Japanese, Kannada, Korean, Malay, Marathi, Polish,
Portuguese, Spanish, Tagalog, Tamil, Telugu, Thai, Turkish, Vietnamese.

## Audio output

- Format: MP3 (24kHz mono, 64–128kbps) or M4A
- Delivery: blob URL through WebSocket, or saved file via `--output`
- Download: `--output` saves to Muse storage → ask for download link →
  approve upload → 48hr public URL at
  `https://muse.ai/files/<viewer_id>/<id>/<token>/<filename>`

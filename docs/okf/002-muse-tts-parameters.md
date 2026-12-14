# OKF-002: Muse TTS Parameter Reference

**Status:** Verified  
**Date:** 2026-12-10  
**Method:** Direct prompting of Muse agent + empirical audio generation  

## Two internal TTS tools

Muse has two routes, exposed as internal MCP tools:

| Tool | Trigger | Voices | Emotion control |
|---|---|---|---|
| `tts speak` | Single `--voice` | 1 | None — brackets read literally |
| `tts synthesize-script` | `--speaker Name=Voice` | 2+ | `--speaker-description`, `--turn-description` |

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

1,044 voices total: 676 male, 367 female, 1 neutral.  
Voice IDs follow the pattern `avocado_v2:<name>`.  
The `docs/reference/voice-list.md` page contains a subset of the catalog, not the full list.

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

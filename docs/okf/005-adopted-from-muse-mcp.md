---
type: Observation
title: "OKF-005: Practices Adopted from muse-mcp"
description: "Observed notes on speech script validation and headless Play-capture audio interception adapted in musectl with third-party attribution."
tags: [speech, page]
verified:
  - { by: "process:live-observation", at: 2026-12-11 }
---

# OKF-005: Practices Adopted from muse-mcp

**Status:** Verified (source read; Play-capture re-tested headless on Windows)
**Date:** 2026-12-11
**Source:** [dtthaison/muse-mcp](https://github.com/dtthaison/muse-mcp) at
`4f5169e` (2026-10-29), MIT License, Copyright (c) 2026 Son Doan.

muse-mcp is a Go MCP server and CLI that drives a logged-in Chrome against
muse.ai. It supports macOS and Linux only (its profile lock uses `flock`). Three
of its practices are adopted here.

## 1. Play-capture audio download

**Source:** `internal/musepage/page.go`, `audioSrcJS` and `toBase64JS`.

A Muse audio result is a player card
(`[data-testid="hatch-chat-attachment-presentation-audio"]`) with no `<audio>`
element until Play is pressed. Pressing `button[aria-label="Play"]` loads a
`blob:` URL into the page-wide player. The capture script records the audio
sources present beforehand, presses Play, polls until a new or playing `blob:`
source appears, pauses it, fetches the blob inside the page, and returns it as
base64 encoded in 32 KiB chunks.

**Consequence:** this replaces the `--output` + download-link + approval flow.
No upload approval and no public link are created, and `--output` is no longer
needed. Chunked base64 also avoids the `Maximum call stack size exceeded` error
that a single `String.fromCharCode` call raises on large clips.

**Implementation:** `tools/inspect/headless_tts_test.py` (`CAPTURE_AUDIO_JS`).

## 2. Pre-flight script checks

**Source:** `internal/prompt/voice.go`, `CheckScript`.

A script is checked before Muse is asked, so no quota is spent on text a voice
would read wrongly: digits, currency symbols, links and email addresses, emoji,
brackets and tags, markdown, consecutive words in capitals, speaker labels, and
length over 4,000 characters.

**Difference:** muse-mcp refuses speaker labels unconditionally, because its
speech tool renders one voice per clip. Here, labels are required in a
multi-speaker script (OKF-002), so the check applies only to single-voice
scripts. muse-mcp's Vietnamese tone-mark check was removed from `script.py`, as
the CLI has no language flag to supply a script language.

**Implementation:** `src/musectl/domain/script.py`, tested in
`tests/domain/test_script.py`.

## 3. One request at a time per login

**Source:** README, "Limitations".

Muse serves one generation per logged-in session at a time. A server in front of
Muse must queue requests per account and must not run concurrent browser
sessions on one profile.

**Implementation:** `src/musectl/adapters/lock.py`. A second generation or `chat send` is refused
with `busy`; nothing queues, and commands that only read Muse take no lock.

## Not adopted

| muse-mcp position | Reason |
|---|---|
| Speech has no emotion control | Superseded by OKF-003: `--speaker-description` and `--turn-description` are accepted (`described_turns` > 0). |
| One voice per clip | Superseded by OKF-002: `--speaker Name=Voice` renders a multi-voice dialogue in one generation. |
| Voice catalog without IDs (`catalog.csv`) | The catalog at amaterupc/muse-voice-catalog carries the same 1,202 voices with `avocado_v2:` IDs. |

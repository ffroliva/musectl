---
type: Observation
title: "OKF-007: Markers of one muse.ai chat turn"
description: "Observed DOM markers for matching a submitted prompt to its generated reply turn in muse.ai chat during headless Playwright runs."
tags: [chat, page]
verified:
  - { by: "process:live-observation", at: 2026-12-13 }
---

# OKF-007: Markers of one muse.ai chat turn

**Status:** Verified for text-to-speech
**Date:** 2026-12-13
**Method:** `tools/inspect/observe_turn.mjs` (logged-in desktop browser, one single-voice turn)
and `tools/inspect/observe_playwright.py` (headless Playwright, one two-voice turn).

## History loads after the composer

The composer `textarea[placeholder="Message"]` is usable before the chat history exists.

In `tests/adapters/muse_turn_capture.html`, the composer also carries
`data-hatch-composer-prehydration-input="true"`. The audio playback button immediately
precedes the slider within the audio card. On 2026-12-18 a local Chromium test matched
both controls after removing the placeholder and accessible labels.

| Time after load (headless) | `[role="log"]` | Message rows |
|---|---|---|
| 1.2 s (composer visible) | absent | 0 |
| 3.1 s | `data-initial-history-motion="pending"` | 0 |
| 3.7 s | `data-initial-history-motion="complete"` | 40 |

A baseline of "messages already there" taken before `complete` is empty, and an old clip
would then pass as new.

## Markers

| Meaning | Marker |
|---|---|
| Message row | `[data-message-id]`, `data-message-role="user"` or `"assistant"` |
| Prompt accepted | a new user row whose content is not `aria-busy="true"`. The row's id can change once, from an optimistic id to the final one |
| Working | `button[aria-label="Stop"]`, then also `button[aria-label="Stop task"]`; `role="status"` reads "Assistant is typing" |
| Audio result | a row holding `[data-testid="hatch-chat-attachment-presentation-audio"]` |
| Finished | the audio card is present and no `Stop` button. `Stop task` can stay a few seconds longer |
| Refused | none: an ordinary answer ([OKF-011](011-media-limits-and-refusals.md)) |
| Weekly video limit reached | a row with a `text_with_button_click` button ([OKF-011](011-media-limits-and-refusals.md)) |
| Plan quota used up | unknown: not observed |

## Control identifiers

On 2026-12-18 the public JavaScript linked from [Muse](https://muse.ai/) defines
`chat_send_message`, `chat_stop_response`, `status_activity_stop_click`,
`chat_remove_attachment_click`, `settings_menu_open_click` and `settings_nav_click`.
The click handler registration code sets `data-pel-click` from the event name or action
target. The local page tests use these identifiers with English, Spanish and Japanese
labels. The public scripts do not establish which signed-in elements carry each identifier.

## Measured runs

| Run | Accepted | Result card | Audio | Size | Weekly usage before → after |
|---|---|---|---|---|---|
| Single voice (`Helio`) | 2.4 s | 10.6 s | MP3, 24 kHz mono, 5.52 s | 108,414 bytes | 2% → 2% |
| Two voices (an `avocado_v2:` ID and an alias) | 0.5 s | 12.5 s | MP3, 24 kHz mono, 5.24 s | 104,190 bytes | 2% → 2% |

Spoken words and voice distinctness were measured on three later clips made with `voice tts`
(two single-voice, one two-voice). A local `faster-whisper` (`small.en`) transcript of each
matched the input text, and no speaker label was spoken. In the two-voice clip the median pitch
of the first speaker's line was 124 Hz (`avocado_v2` ID) and of the second 174 Hz
(`Calming Shawl`).

## Long messages

A user row shows the whole message: a 766-character speech prompt was present in full in its
row. Longer messages are not measured.

## Prompts used

```
Generate voice audio: --voice "Helio" --speed 100 --format mp3 --text "..."
```
```
Generate conversation:
--speaker Marcus=avocado_v2:vd2_r82_rep5k_0172_v068_28k_g5k
--speaker Elena=Calming Shawl
--speed 100
--format mp3
--text "Marcus: ...
Elena: ..."
```

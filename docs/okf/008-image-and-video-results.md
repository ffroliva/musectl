---
type: Observation
title: "OKF-008: Image and video results in muse.ai chat"
description: "Observed DOM structure, attachments and media viewers for Muse image t2i/i2i and video t2v/i2v/r2v outputs in muse.ai chat."
tags: [image, video, page]
verified:
  - { by: "process:live-observation", at: 2026-12-13 }
  - { by: "process:live-observation", at: 2026-12-24 }
---

# OKF-008: Image and video results in muse.ai chat

**Status:** Verified for one run of each mode
**Date:** 2026-12-13
**Method:** `tools/inspect/observe_turn.mjs` (logged-in desktop browser) for the generations,
`tools/inspect/inspect_media_page.py` (headless Playwright, sends nothing) for attachments and viewers.

## Measured runs

| Mode | Result card | File | Aspect asked → got | Weekly usage |
|---|---|---|---|---|
| Text to image | 21.6 s | WebP 2048×1152, 582,032 bytes | 16:9 → 16:9 | 2% → 2% |
| Image edit, 1 reference | 16.7 s | WebP 1152×2048, 583,084 bytes | 9:16 → 9:16 | 2% → 2% |
| Text to video | 41.5 s | MP4, H.264 + AAC, 1280×720, 10.0 s, 10,793,036 bytes | 16:9 → 16:9 | 2% → 5% |
| Image to video, 1 reference | 44.3 s | MP4, H.264 + AAC, 704×1248, 10.0 s, 5,379,587 bytes | 9:16 → 9:16 | 5% → 7% |
| Reference to video, 2 references | 51.5 s | MP4, H.264 + AAC, 1280×720, 10.0 s, 7,770,591 bytes | 16:9 → 16:9 | 7% → 10% |

- **Duration was not honoured in this run.** The text-to-video prompt asked for 5 seconds and the
  result was 10 seconds. All three videos were 10.0 seconds. Later runs in side chats did follow
  a length in seconds; see the length bounds below.
- **Clip length, measured on 2026-12-16.** The 29 videos then in the Library, from all three
  modes, were each 10.000 s at 24 fps. One later prompt in a new side chat asked for three
  separate short videos, one sound effect each; the three clips were 5.0 s, 6.0 s and 5.0 s,
  1280×720, and weekly usage went from 84% to 92% across them. Whether the wording or the side
  chat made them shorter is not known. Muse's assistant lists no length setting for its video
  tool.
- **Length bounds, measured on 2026-12-16.** Each prompt went to a new side chat; durations were
  read with ffprobe from the downloaded files, all 1280x720 at 24 fps.

  | Prompt asked for | Clip | Weekly usage |
  |---|---|---|
  | two clips, "exactly two seconds" and "exactly four seconds" | 2.000 s and 4.000 s | 92% to 96% |
  | one "short" clip | 5.000 s | 96% to 99% |
  | one clip "exactly twenty seconds long" | 20.000 s, 27,923,116 bytes | 99% to 100% |

  The assistant stated that the generator's minimum is 4 seconds and that the 2 second clip was
  cut from a 4 second one. The 2 second file was encoded by a different encoder version than the
  generated clips, which agrees with that statement. The 20 second clip carries the generated
  clips' encoder version and shows no scene cut.
- **Thirty seconds in the main chat, measured on 2026-12-17.** `musectl video t2v` with a prompt
  asking for a clip "exactly thirty seconds long" saved a 30.000 s clip, 1280x720 at 24 fps,
  50,825,339 bytes, with the generated clips' encoder version and no scene cut. The command took
  311 s. A length in seconds is therefore followed in the main chat as well; the 10 second result
  recorded above for a 5 second request is older behaviour. The upper limit was not reached.
- **Usage past the weekly limit.** Before the 20 second clip, weekly usage was 99% and the
  top-up balance was untouched. Afterwards weekly usage read 100%, `quota_status` stayed
  `SUFFICIENT`, and `topup_balance` fell by 383,066, about 0.3% of the balance. Generation continues
  past the weekly limit and draws on the top-up balance. The 30 second clip, made at 100% weekly
  usage, took 610,672 from `topup_balance`. Both clips cost about 20,000 of that balance per
  second of video. How that balance relates to the token figure in the page's label is not
  known.
- Images arrive as WebP only. The viewer's `Save` gives the same file.
- The image-to-video request used a 9:16 reference, so this run does not tell whether the
  request or the reference set the aspect. Later runs through the command line, which asks for
  no aspect in image-to-video, took the source picture's shape: a tall source gave 704×1248 and
  a wide one 1248×704.
- With two references, the scene followed the first and the sail colour approximated the
  second (a flat magenta square).

## Runs through the command line

| Command | File | Elapsed | Weekly usage |
|---|---|---|---|
| `image t2i --aspect 1:1` | WebP 1600×1600, 306,710 bytes | 26 s | 10% → 10% |
| `image i2i`, 2 references, `--aspect 9:16` | WebP 1152×2048, 573,442 bytes | 29 s | 10% → 10% |
| `image i2i`, 1 PNG reference of 1200×630, no aspect (2026-12-28) | PNG 2000×1040, 928,818 bytes | 27 s | not read |
| `image t2i`, no aspect, prompt with `*`, `**` and backticks | WebP 1920×1280, 445,028 bytes | 29 s | not read |
| `video t2v --aspect 9:16` | MP4, H.264 + AAC, 720×1280, 10.0 s, 11,349,603 bytes | 54 s | 10% → 13% |

The two-reference edit shows content from both references (the second reference's colour on
a flag placed on the first reference's lighthouse).

The repeated runs of every command, with times and sizes, are in
[Live verification](../LIVE_VERIFICATION_v0.2.0.md).

## Attaching files

`input[type="file"]` accepts several files. Each attached file adds one
`button[aria-label="Remove attachment"]`, and `button[aria-label="Send"]` appears. No dialog
follows.

**The `Remove` buttons do not mean the upload is finished.** With two 11.7 MB images (headless,
nothing sent) both buttons showed after 0.4 to 0.9 s while `Send` stayed disabled until 2.5 to
2.9 s, with or without text in the composer. A sender waits for `Send` to be enabled before
pressing Enter. What Enter does while `Send` is disabled is unknown.

## Result cards and viewers

Cards are lazy: an image card has no `img` or button until it is scrolled into view.

| Result | Card | Full file |
|---|---|---|
| Image | `[data-testid="hatch-chat-attachment-presentation-image"]`, a 498-wide thumbnail and `button[aria-label^="Open generated image "]` | the `img` wider than a thumbnail in the slide, `[data-hatch-media-lightbox] [role="group"]`. The viewer is a gallery of every chat image |
| Video | `[data-testid="hatch-chat-attachment-presentation-video"]`; `[data-testid="chat-video-placeholder"]` while it is prepared | the `video` in `[data-hatch-media-lightbox]`, a `blob:` URL |

**The first opening shows a full-size preview before the slide.** On 2026-12-24, in four fresh
pages with two existing images, a full-size `img` outside the slide appeared 0.18 to 0.21 s after
the click and was gone at 0.34 s. The slide's `img` followed at 0.46 to 0.48 s, as another element
with another `blob:` URL. Both held the same bytes. A second opening in the same page showed no
preview. A reader takes the slide's picture only.

The viewer is a `[role="dialog"]`, but it is told apart by `data-hatch-media-lightbox`: another
dialog can come first in the page.

The redacted capture in `tests/adapters/musectl_capture.html` contains
`data-hatch-thread-media` on the image button and on the video element with
`role="button"`. Both viewers have a close button with `data-pel-click="media_close"`.
On 2026-12-18 a local Chromium test matched these controls after removing all accessible
labels and placeholder text from the capture.

The full file is read by fetching the element's source inside the page. Headless Chromium
returned the same byte counts as the desktop browser and reports H.264 playback support.

## Not observed

Refusal and out-of-quota markers.

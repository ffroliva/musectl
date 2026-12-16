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

- **Duration is not honoured.** The text-to-video prompt asked for 5 seconds and the result was
  10 seconds. All three videos were 10.0 seconds.
- **Clip length, measured on 2026-12-16.** The 29 videos then in the Library, from all three
  modes, were each 10.000 s at 24 fps. One later prompt in a new side chat asked for three
  separate short videos, one sound effect each; the three clips were 5.0 s, 6.0 s and 5.0 s,
  1280×720, and weekly usage went from 84% to 92% across them. Whether the wording or the side
  chat made them shorter is not known. Muse's assistant lists no length setting for its video
  tool.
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
| Image | `[data-testid="hatch-chat-attachment-presentation-image"]`, a 498-wide thumbnail and `button[aria-label^="Open generated image "]` | the one `img` in `[data-hatch-media-lightbox]` that is not a thumbnail. The viewer is a gallery of every chat image |
| Video | `[data-testid="hatch-chat-attachment-presentation-video"]`; `[data-testid="chat-video-placeholder"]` while it is prepared | the `video` in `[data-hatch-media-lightbox]`, a `blob:` URL |

The viewer is a `[role="dialog"]`, but it is told apart by `data-hatch-media-lightbox`: another
dialog can come first in the page.

The full file is read by fetching the element's source inside the page. Headless Chromium
returned the same byte counts as the desktop browser and reports H.264 playback support.

## Not observed

Refusal and out-of-quota markers.

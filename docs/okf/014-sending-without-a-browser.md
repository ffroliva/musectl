---
type: Observation
title: "OKF-014: Sending a prompt without a browser"
description: "Observed muse.ai chat stream request, the ids in its reply, and how a finished file appears in the chat history, used by --transport noise."
tags: [chat, noise]
verified:
  - { by: "process:live-observation", at: 2026-12-29 }
---

# OKF-014: Sending a prompt without a browser

**Status:** Verified for speech, one image prompt and one text-only exchange
**Date:** 2026-12-28 and 2026-12-29
**Method:** the scripts muse.ai loads, read-only history requests (key names, counts and order only),
one paid prompt each for speech and an image, and one text-only prompt in the main chat.

## The request

`POST /chat/stream` over the Noise connection takes `items` (`{"type": "text", "text": ...}`), `node_id`
(an id of the device), `capabilities` (what the page can draw; an empty list is accepted) and, for a
side chat, `session_id`.

The first line of the reply holds `channel`, `is_thread`, `message_id`, `reply_to_message_id` and
`session_id`. The page takes `reply_to_message_id`, or else `message_id`, as the id of the accepted
prompt. In both paid runs that id was the prompt's `message_id` in the history.

## A text-only reply

On 2026-12-29, a single request over Noise asked for a specific one-word reply.
The check compared identifiers in memory before redacting their values.
Both `message_id` and `reply_to_message_id` in the acknowledgement matched the prompt's
`message_id` in the history. The assistant entry's `reply_to_message_id` differed from that id.

The first matching history read was 4.7 s after acknowledgement. The assistant text matched
the requested word after trimming surrounding whitespace. A separate browser check then
found the exact word in the chat. The assistant entry had `display_text_ready` set to
`true` and a payload status of `completed`. Polling stopped at the first match, so this
observation does not establish that either field marks the end of a reply.

## The result

The history lists a finished file as an entry of its own after its prompt. Of the 28
prompts read, 23 were followed by one file, one by two and four by none. The entry names the file as `sandbox:/workspace/...`; the workspace
read returns its bytes.

* The entry does not name its prompt. A file that finishes late cannot be told from the file of a
  newer prompt.
* In the 100 newest history events read on 2026-12-29, eight prompts were answered with a video. None of them
  had an image entry before the video, and none of the three prompts answered with an image got a video later.
* The entry's `reply_to_text` is not the text of its prompt.
* A short text comes first for an image or a video, and its status is already `completed`: that status does not
  mean that the answer is finished.
* The speech clip was an MP3, ready 23 s after the start of the command. The image was a PNG, ready after 33 s.

## The first connection after a pause

The first connection after a pause failed several times, and the next one worked. In the two cases where the
status was recorded, after at least 25 minutes without a connection, the WebSocket upgrade was refused with
HTTP status 502 after 2.9 s and 3.2 s, and accepted at 7.2 s and 8.3 s. Nothing had been sent.

## The size of the parts of an answer

A large JSON answer arrives in parts of at most 16 KiB: 521,000 bytes of chat history came in 34 parts within
0.8 s. The time limit of an answer therefore grows while a large answer arrives.

## Not observed

* A prompt with attached pictures, a new side chat, or a video sent this way.
* The state Muse reports while it still works on an earlier prompt.

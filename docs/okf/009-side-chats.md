---
type: Observation
title: "OKF-009: Side chats"
description: "Observed muse.ai side chat addresses, the fallback of an unknown id to the main chat, and how side chats differ from spaces, used by --chat."
tags: [chat]
verified:
  - { by: "process:live-observation", at: 2026-12-16 }
  - { by: "process:live-observation", at: 2026-12-20 }
---

# OKF-009: Side chats

**Status:** Verified
**Date:** 2026-12-16; the redraw of a new chat 2026-12-20
**Method:** headless Playwright with a saved session (page loads, nothing sent), one paid prompt
in a new side chat on each date, and `musectl chat list`.

## What a side chat is

Besides the main chat, an account can hold side chats: separate conversations, each with its own
history and media. The chat switcher (`hatch-chat-switcher-trigger`) lists the main chat and
the side chats and offers `New side chat` (`hatch-chat-compose`). `chat list` returns every side
chat with `primary: false`; Muse gives each a title after its first prompt.

A space is a different thing: a web page or small app that Muse's assistant builds when asked
(`Create a space` only types `I want to make a space about` into the composer). A space has no
chat of its own, and generated media is not stored in it.

## Addresses

| Address | Measured result |
|---|---|
| `/thread/<side chat id>` | that side chat, with its history |
| `/thread/<main chat id>` | the main chat |
| `/thread/new` | an empty chat; after the first prompt the address becomes `/thread/<new id>` |
| `/thread/<unknown id in the id format>` | the address changes to `/` and the main chat shows, 2.5 to 4 s after loading and before the history finishes loading |
| `/thread/<text not in the id format>` | the address stays; about 4 s after loading the composer is removed from the page, `Something went wrong` shows, and the history never finishes loading |
| any `/thread/...` address while signed out | the address changes to `/`, the public landing page, with no composer |

The HTTP status says nothing about the id. On 2026-12-23 a signed-in browser read status 200 for
`/`, `/thread/new`, an unknown id, a text not in the id format and a path that does not exist.

Because an unknown id shows the main chat rather than an error, musectl checks the page address
after the history loads and again before it sends a prompt. A chat address without a composer
means an id muse.ai cannot read; a move to `/` without a composer means the session is signed
out.

## One prompt in a new side chat

The prompt asked for three separate short videos. The chat produced three clips in 100 s and
took the title `Generate short sound effect videos`. `chat media <id>` downloaded the three
clips from it.

## The first prompt redraws the chat

Measured on 2026-12-20 with one voice prompt sent from `/thread/new`, times from pressing Enter:

| Time | Address | The prompt's row |
|---|---|---|
| 0.1 s | `/thread/new` | shown, busy, with a temporary message id |
| 0.8 s | `/thread/new` | a new node with the final message id |
| 1.1 s | `/thread/<id>` | absent |
| 1.3 s | `/thread/<id>` | a new node with the same message id |

musectl therefore follows the row by its message id while it waits for the result. A row with
another id, or a second match, is still reported as `ambiguous-result`.

## Unknown

- Whether a side chat with no prompt is kept.
- How side chats are renamed.
- Whether a deletion works as the page's scripts describe it, and what happens to the chat's files. The
  scripts, read on 2026-12-29, send `POST /session/delete` with `{"method": "/api/session/delete",
  "session_id": "<id>"}`, offer it for side chats only, and treat the error code `conflict` as a reply that is
  still running. No deletion has been observed.

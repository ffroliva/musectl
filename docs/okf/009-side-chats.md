# OKF-009: Side chats

**Status:** Verified
**Date:** 2026-12-16
**Method:** headless Playwright with a saved session (page loads, nothing sent), one paid prompt
in a new side chat, and `musectl chat list`.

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
| `/thread/<text not in the id format>` | the composer disappears and the history never finishes loading |

Because an unknown id shows the main chat rather than an error, musectl checks the page address
after the history loads and again before it sends a prompt.

## One prompt in a new side chat

The prompt asked for three separate short videos. The chat produced three clips in 100 s and
took the title `Generate short sound effect videos`. `chat media <id>` downloaded the three
clips from it.

## Unknown

- Whether a side chat with no prompt is kept.
- How side chats are renamed or deleted.

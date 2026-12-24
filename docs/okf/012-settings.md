---
type: Observation
title: "OKF-012: Settings"
description: "Observed sections of the muse.ai Settings dialog, and what Muse says it can read or change from a chat, as background for account commands in musectl."
tags: [settings, account]
status: draft
verified:
  - { by: "process:live-observation", at: 2026-12-23 }
---

# OKF-012: Settings

**Status:** The sections are observed; what Muse says about itself is not tested
**Date:** 2026-12-23

## The sections of the dialog

The Settings dialog of one free account, opened in a browser and read without changing anything.

| Section | Holds |
|---|---|
| General | plan usage, additional tokens, language, mode (light, dark, system), theme colour |
| Browser | permissions of the cloud browser: websites, saved credentials, downloads, uploads, background sync; clearing its cookies |
| Connectors | the apps that can be connected, and the connected ones |
| Wallet, Secure store | not opened |
| Permissions | the default for connectors and for web access (ask for some actions, or always ask), saved approvals and their reset |
| Messaging channels | other apps connected to the chat, such as WhatsApp |
| Devices | the phones and computers that are linked |
| Data controls | the switch that lets Meta use interactions to improve its models, memory import, data export, and `Reset Muse`, which deletes the data of the account |
| Voice and avatar | the voice of Muse in calls, and the live avatar |
| Help & support, Legal info | links |

- Escape does not close the dialog; its Close button does.
- The heading of a section can show before its controls. In one read, the controls of Browser,
  Permissions and Data controls were absent directly after the click and present 0.3 s later.
  In one of 40 further reads, General showed a loading state first, and its theme colours came
  between 5 and 7 s after the heading.
- The chosen mode has `aria-pressed="true"`, the chosen theme colour and permission are checked
  radio buttons, and switches carry `aria-checked`. The name of the Data controls switch comes
  from `aria-labelledby`; the name of the live avatar switch comes from `aria-label`.
- The cookie named `theme` holds the state of a promotion, not the theme colour. The
  values of the sections were not found in the page document or in its web requests.
- The voice in this dialog is the voice of Muse in calls. Whether it affects
  [`voice tts`](002-muse-tts-parameters.md), where the prompt names the voice, is unknown.

- The voice row opens a picker with a search box and one radio button for each voice. It shows 100
  voices first; the search also finds others. The name of a radio button holds the voice, its tone
  and its accent, and the preview button beside it holds the voice name alone.
- Each permission of the cloud browser is a button that opens a menu outside the dialog:
  `Ask` and `Deny` for uploads, `Allow` and `Deny` for background sync, all three for downloads.

## What a change does

Each setting was changed once or twice on one account, read in a new browser with the same
session, and set back.

| Setting | A new browser shows the change | Kept by |
|---|---|---|
| Theme colour | yes | the account |
| Live avatar | yes | the account |
| Default for connectors, for web access | yes | the account |
| Voice of calls | yes | the account |
| Upload permission of the cloud browser | yes, marked `Custom` | the account |
| Mode (light, dark, system) | no | the browser: it survives a page load, but not a new browser |

- The page shows a change before Muse has saved it. A browser that closed directly after the
  click lost a change of the live avatar; one that stayed open for 3 s kept it.
- The upload permission was `Ask`, and `Custom, Ask` after it was set to `Deny` and back. Its menu
  has no entry that removes the mark. `Reset to defaults` was not tried.
- The switch for model improvement and the other permissions of the cloud browser were not
  changed, so what a change does there is unknown.

## What Muse says it can do from a chat

Muse was asked once, in text, what it can read or change. This is its own description. None of the
changes was tried from a chat.

| Setting | Read | Change |
|---|---|---|
| Theme and mode | unknown | yes |
| Voice, avatar | yes | yes |
| Memory, scheduled tasks | yes | yes |
| Linked devices | yes | unlink only |
| Messaging channels | status only | disconnect only |
| Permissions and approvals | yes | no |
| Use of interactions to improve models | unknown | no |
| Official data export, sign-out | no | no |

## What this means for musectl

musectl reads plan usage from this dialog ([OKF-006](006-usage-and-token-balance.md)) and account
settings through `musectl settings show`. `musectl settings set` changes the settings that the
account keeps and that were tried above; it clicks the control once, leaves that browser open and
reads the value in a second one. A change asked for in a chat depends on how Muse understands the message, and its answer in words does not prove the change.

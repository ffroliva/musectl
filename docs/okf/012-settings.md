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
| Permissions | the default for connectors and for web access (ask for some actions, or always ask), saved approvals and their reset |
| Messaging channels | other apps connected to the chat, such as WhatsApp |
| Devices | the phones and computers that are linked |
| Data controls | the switch that lets Meta use interactions to improve its models, memory import, data export, and `Reset Muse`, which deletes the data of the account |
| Voice and avatar | the voice of Muse in calls, and the live avatar |
| Help & support, Legal info | links |

- Escape does not close the dialog; its Close button does.
- The heading of a section can show before its controls. In one read, the controls of Browser,
  Permissions and Data controls were absent directly after the click and present 0.3 s later.
- The chosen mode has `aria-pressed="true"`, the chosen theme colour and permission are checked
  radio buttons, and switches carry `aria-checked`. The name of the Data controls switch comes
  from `aria-labelledby`; the name of the live avatar switch comes from `aria-label`.
- Two browsers signed in to the same account showed the same values. No value was changed, so
  whether a change in one browser reaches the other is unknown.
- The cookie named `theme` holds the state of a promotion, not the mode or the theme colour. The
  values of the sections were not found in the page document or in its web requests.
- The voice in this dialog is the voice of Muse in calls. Whether it affects
  [`voice tts`](002-muse-tts-parameters.md), where the prompt names the voice, is unknown.

## What Muse says it can do from a chat

Muse was asked once, in text, what it can read or change. This is its own description. None of the
changes was tried.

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
settings through `musectl settings show`, and changes nothing in it. A change asked for in a chat
depends on how Muse understands the message, and its answer in words does not prove the change.

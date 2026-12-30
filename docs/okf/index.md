---
okf_version: "0.3"
title: "Observed knowledge facts: how muse.ai behaves"
description: "Index of observed knowledge facts (OKF) documenting live muse.ai behaviour verified from browser spikes for musectl."
license: MIT
---

# Observed knowledge facts

How muse.ai behaves, as seen on the live site and not taken from its documentation. The folder is an
[Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format) bundle: the
front matter of each page states what it describes and on which days it was checked. One page
records a measurement of the project's own CI instead.

* [OKF-002: Muse TTS Parameter Reference](002-muse-tts-parameters.md) - Observed Meta Muse text to speech parameters and prompt syntax verified empirically against live muse.ai audio generation.
* [OKF-003: Emotion and Delivery Control](003-emotion-and-delivery-control.md) - Observed A/B findings on plain text versus bracketed tags and delivery descriptions in Meta Muse text to speech turns.
* [OKF-005: Practices Adopted from muse-mcp](005-adopted-from-muse-mcp.md) - Observed notes on speech script validation and headless Play-capture audio interception adapted in musectl with third-party attribution.
* [OKF-006: Usage and Token Balance](006-usage-and-token-balance.md) - Observed muse.ai Settings network calls for weekly plan usage, reset time and additional token balance read by musectl credits.
* [OKF-007: Markers of one muse.ai chat turn](007-chat-turn-markers.md) - Observed DOM markers for matching a submitted prompt to its generated reply turn in muse.ai chat during headless Playwright runs.
* [OKF-008: Image and video results in muse.ai chat](008-image-and-video-results.md) - Observed DOM structure, attachments and media viewers for Muse image t2i/i2i and video t2v/i2v/r2v outputs in muse.ai chat.
* [OKF-009: Side chats](009-side-chats.md) - Observed muse.ai side chat addresses, the fallback of an unknown id to the main chat, and how side chats differ from spaces, used by --chat.
* [OKF-010: Accounts](010-accounts.md) - Observed muse.ai accounts: one Muse account per Meta account, so every email address of that Meta account signs in to the same usage and chats.
* [OKF-011: Media Limits and Refusals](011-media-limits-and-refusals.md) - Observed muse.ai replies when the weekly video generation limit is reached or a prompt is refused, and how musectl tells them apart.
* [OKF-012: Settings](012-settings.md) - Observed sections of the muse.ai Settings dialog, and what Muse says it can read or change from a chat, as background for account commands in musectl.
* [OKF-013: CI shard timing](013-ci-shard-timing.md) - Measured time of each runner system in one musectl CI run: queueing for macOS runners, not the tests, set the length of the run.
* [OKF-014: Sending a prompt without a browser](014-sending-without-a-browser.md) - Observed muse.ai chat stream request, the ids in its reply, and how a finished file appears in the chat history, used by --transport noise.
* [OKF-015: Goals, scheduled tasks and connectors](015-account-reads.md) - Observed key names and types of the muse.ai replies for goals, scheduled tasks, task runs and connectors, read over the Noise transport.
* [OKF-016: Approvals](016-approvals.md) - Observed key names and types of the muse.ai reply that lists requests for the user's approval, used by approvals list.

---
type: Observation
title: "OKF-011: Media Limits and Refusals"
description: "Observed muse.ai replies when the weekly video generation limit is reached or a prompt is refused, and how musectl tells them apart."
tags: [video, limits, page]
verified:
  - { by: "process:live-observation", at: 2026-12-20 }
  - { by: "process:live-observation", at: 2026-12-23 }
---

# OKF-011: Media Limits and Refusals

**Status:** Verified
**Date:** 2026-12-20 to 2026-12-23
**Method:** the chats of runs that had already ended were read with `musectl chat show`, their
page structure was read in a signed-in browser, and their times come from `musectl history list`.
No prompt was sent to provoke a limit or a refusal.

## The weekly video limit

Video has a limit of its own, apart from the weekly quota of the plan. Four requests met it on
one free account: two on 2026-12-20 and two on 2026-12-22. Each chat shows the same sequence:

| After the prompt | Message |
|---|---|
| 3 s | an ordinary answer that says the clip is being made |
| 7 to 15 s | the notice: `You've reached your weekly video generation limit. Upgrade now to create more videos.` |
| 3 to 7 s after the notice | an ordinary answer that says no file was made; its wording differs each time |

- Neither the notice nor the answers give a reset time. The answers describe the limit as
  covering the last 7 days.
- `musectl credits` does not show the limit. On 2026-12-23, in the same usage week, it read 32 %
  of the weekly quota used with the status `SUFFICIENT`.
- Speech still worked on 2026-12-20 after the video limit was reached.

## The notice in the page

| Part | Marker |
|---|---|
| Message row | `[data-message-id][data-message-role="assistant"][data-message-has-presentation="true"]` |
| Its button | `button[data-pel-click="text_with_button_click"]`, labelled `Upgrade`, in the side chats; a notice in the main chat has none |
| Its text | after the hidden speaker label, begins with `You've reached your weekly video generation limit.` |

An ordinary answer can quote the same words, but it has no presentation marker and does not begin
with them. Other presentation rows exist, for example media cards. musectl needs both the marker
and the beginning, not the button, and ends the run as [`quota-exhausted`](../problems.md#quota-exhausted) once Muse has finished
answering. Before this was known, a run waited for the text to stay unchanged for 180 s and ended
as `no-media`: two runs took 214 s and 228 s.

## A refused prompt

One refusal was observed, on 2026-12-21: an image edit that asked for a character from a film.
Muse answered `I couldn't generate that one`, named the part it would not draw and offered two
other pictures. It is an ordinary answer with no marker of its own, and Muse states that it words
each refusal itself. musectl therefore reports it as [`no-media`](../problems.md#no-media), with
the start of the reply in `detail`. The run did not change the quota percentage, which read 29
before and after.

## Unknown

- The notice of an image or speech limit, or of a used-up plan quota. Muse named a daily limit in
  one chat summary; no daily notice was seen.
- The notice in a language other than English. musectl then reports `no-media`.
- What a limited or locked account shows.

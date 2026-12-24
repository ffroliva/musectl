---
type: Observation
title: "OKF-003: Emotion and Delivery Control"
description: "Observed A/B findings on plain text versus bracketed tags and delivery descriptions in Meta Muse text to speech turns."
tags: [speech, prompt]
verified:
  - { by: "process:live-observation", at: 2026-12-10 }
  - { by: "process:live-observation", at: 2026-12-23 }
  - { by: "process:live-observation", at: 2026-12-24 }
---

# OKF-003: Emotion and Delivery Control

**Status:** Verified  
**Date:** 2026-12-10  
**Method:** Muse ran its own A/B tests comparing plain vs bracketed vs described turns  

## Key finding

Stage directions in brackets (`[angrily]`, `[whispering]`) do NOT work as
emotion cues. The TTS engine has no emotion catalog. Emotion is controlled
through two hidden free-text parameters on the script route only.

## What does NOT work

| Technique | On `tts speak` | On `tts synthesize-script` |
|---|---|---|
| `[angrily] text` | Read literally as "angrily text" | Silently dropped, `described_turns: 0` |
| `[whispering] text` | Read literally | Silently dropped |
| `(pause)` | Read literally | Dropped per docs |

Muse's empirical test (same line, same voice, same speed):

```
tts speak:
  Plain: "I told her she couldn't come in!" → 2.68s, 63,102 bytes
  "[angrily] I told her she couldn't come in!" → 3.16s, 70,782 bytes
  Extra 0.48s = the word "angrily" spoken aloud

tts synthesize-script:
  Plain → 2.40s
  [angrily] → 2.40s
  [whispering] → 2.24s
  Plain again → 2.24s
  All returned described_turns: 0
```

## What DOES work

### 1. `--speaker-description "Name=text"` (per-speaker)

Applied to all turns by that speaker. Free text — no fixed vocabulary.

```
--speaker-description "Marcus=intense, brooding, barely containing rage"
--speaker-description "Elena=empathetic, increasingly distressed"
```

Measured on 2026-12-23: the route also accepts a single speaker. The sentence of the speed
measurement in [OKF-002](002-muse-tts-parameters.md), sent as `Generate conversation:` with
`--speaker Marcus=Helio`, `--speaker-description "Marcus=deep, calm, unhurried"` and `--speed 100`,
gave 7.82 s of speech with a median pitch of 84 Hz; the same voice without a description gave
5.70 s and 90 Hz. This is one clip each. Descriptions for several speakers sent by musectl are not
measured.

Measured on 2026-12-24: a description and a speed apply together. The same sentence, split into two
paragraphs and sent by `musectl voice tts` with a custom voice (Helio, speed 80, "deep, calm,
unhurried"), gave 10.50 s of speech with a median pitch of 83 Hz. A local transcript of the clip
holds the whole sentence and not the label `Narrator`. This is one clip.

### 2. `--turn-description "N=text"` (per-turn, 1-based)

Applied to one specific turn. Overrides or augments the speaker description.

```
--turn-description "1=calm, measured delivery"
--turn-description "2=shocked whisper"
--turn-description "3=rising anger, shouting"
```

Muse confirmed: with `--turn-description`, the tool reports `described_turns: 1`
(vs 0 without). The description is "sent next to the voice as the session's
description (the TTS service's style control)."

### 3. Voice choice

Each voice in the catalog has a built-in tone (Warm, Dramatic, Soothing,
Energetic, etc.). Picking the right voice is the strongest delivery lever.

### 4. Text itself

Punctuation and wording affect delivery:
- `!` for emphasis
- `...` for pauses
- `CAPS` for stress
- Shorter sentences for urgency
- Longer, flowing sentences for calm

### 5. Speed (1–200)

Global or per-render. `--speed 130` for urgency, `--speed 80` for gravity.

## Correct format for emotional dialogue

```
--speaker Marcus=Dramatic Thundercloud
--speaker Elena=Calming Shawl
--speaker-description "Marcus=intense narrator, brooding"
--speaker-description "Elena=empathetic listener, emotionally reactive"
--turn-description "1=calm, measured, setting the scene"
--turn-description "2=shocked whisper, disbelief"
--turn-description "3=rising anger, shouting in fury"
--turn-description "4=tearful, voice breaking"
--turn-description "5=bitter quiet laugh, resigned"
--turn-description "6=furious, explosive outrage"
--speed 100
--format mp3
--output "emotional_scene.mp3"
--text "Marcus: She showed up at three in the morning with a suitcase and a court order.
Elena: No, she didn't.
Marcus: I told her she couldn't come in! I said get out of my house!
Elena: And what did she do?
Marcus: She smiled and said I had no choice.
Elena: That woman has NO shame! NONE!"
```

No brackets in `--text`. Clean dialogue only. Emotions in `--turn-description`.

## Consequence for proxy design

The proxy's API must expose `speaker_descriptions` and `turn_descriptions` as
request fields. These map directly to the hidden `--speaker-description` and
`--turn-description` flags. Since they are free text, no enum validation is
needed — pass through whatever the caller sends.

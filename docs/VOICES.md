# Voices

The Muse catalog contains 1,249 voices (measured on 2026-12-16), and `musectl voice list` lists
all of them. This page covers a subset of fourteen voices recorded in the
[voice list](reference/voice-list.md); the repository does not contain the full catalog.
The voices that the list marks as tested appear first. The list does not mark the others as
tested; of those, Helio appears in a live run recorded in
[OKF-007](okf/007-chat-turn-markers.md).

Each example creates an MP3 in the current directory. A voice description below repeats the
list's style wording; the accompanying use is a suggestion based on that wording.

## Tested voices

| Alias | Gender | Style | A use it may suit | Command |
|---|---|---|---|---|
| Dramatic Thundercloud | M | Deep, Crisp, Dramatic | A dramatic announcement | `musectl voice tts "The storm is moving closer." --voice "Dramatic Thundercloud" --out-file storm.mp3` |
| Calming Shawl | F | Low, Soothing | A calm welcome | `musectl voice tts "Welcome. Take a moment to settle in." --voice "Calming Shawl" --out-file welcome.mp3` |
| Breathless Windchime | F | Very high, Resonant | A bright greeting | `musectl voice tts "Good morning. The day is ready to begin." --voice "Breathless Windchime" --out-file morning.mp3` |
| Looming Foghorn | M | Dramatic, Pirate | A pirate character's line | `musectl voice tts "The treasure is beyond the headland." --voice "Looming Foghorn" --out-file treasure.mp3` |

## Notable voices

These aliases, genders, and styles come from the notable entries in the catalog list. Apart
from Helio, no record shows that they have been tried with musectl.

| Alias | Gender | Style | A use it may suit | Command |
|---|---|---|---|---|
| Aria | F | Warm, Friendly | A friendly introduction | `musectl voice tts "Hello, and thank you for joining us." --voice Aria --out-file hello.mp3` |
| Coppery Crown | F | Commanding, Queen | A royal announcement | `musectl voice tts "The council will meet at dawn." --voice "Coppery Crown" --out-file council.mp3` |
| Dynamic Sparkler | F | Confident, Dynamic | A confident invitation | `musectl voice tts "Come along and see what is possible." --voice "Dynamic Sparkler" --out-file invitation.mp3` |
| Regal Icicle | F | Steely, Queen | A formal decree | `musectl voice tts "The decision is final." --voice "Regal Icicle" --out-file decree.mp3` |
| Animated Cymbal | F | Nigerian, Intense | An intense story opening | `musectl voice tts "At sunrise, the whole city began to move." --voice "Animated Cymbal" --out-file sunrise.mp3` |
| Helio | M | Gentle, Friendly | A calm narration | `musectl voice tts "The harbour lights came on one after another." --voice Helio --out-file harbour-lights.mp3` |
| Boomy Mountain | M | British, Regal, Deep | A formal introduction | `musectl voice tts "Allow me to introduce our guest." --voice "Boomy Mountain" --out-file guest.mp3` |
| Confident Trumpet | M | Passionate, Storyteller | A story opening | `musectl voice tts "The map appeared on the table overnight." --voice "Confident Trumpet" --out-file map.mp3` |
| Wise Lighthouse | M | Calm, Wise | A reflective note | `musectl voice tts "Some journeys begin with a single question." --voice "Wise Lighthouse" --out-file journey.mp3` |
| Intense Cymbal | M | Polished, Villain | A villain's line | `musectl voice tts "You have arrived exactly when I expected." --voice "Intense Cymbal" --out-file expected.mp3` |

## Dialogue recipes

Each line starts with a speaker name. `--speaker` maps each name to a voice; the names are not
spoken. These pairings are examples, not claims about untested voices.

### A guide and a visitor

Save as `garden.txt`:

```text
Guide: The garden opens just after sunrise.
Visitor: Then I will come early and walk the long path.
```

```sh
musectl voice tts --text-file garden.txt --speaker "Guide=Helio" --speaker "Visitor=Aria" --out-file garden.mp3
```

### Two people at a harbour

Save as `boat.txt`:

```text
Marcus: Did the boat come back before dark?
Elena: It did, just as the wind dropped.
```

```sh
musectl voice tts --text-file boat.txt --speaker "Marcus=Dramatic Thundercloud" --speaker "Elena=Calming Shawl" --out-file boat.mp3
```

## Shaping the tone

A custom voice keeps a Muse voice together with a speed and a style in free words:

```sh
musectl voice custom create Marcus --voice Helio --speed 70 --style "deep, calm, unhurried"
musectl voice tts "The storm is moving closer." --voice Marcus --out-file storm.mp3
```

Muse follows the speed, and a style changed the delivery in the one clip measured
([OKF-003](okf/003-emotion-and-delivery-control.md)). What a particular style does is unknown until
it is heard. See [Usage](USAGE.md#musectl-voice-custom-create) for the rules.

The text shapes delivery too. Punctuation, sentence length, and
capitals can shape delivery: the [emotion and delivery observation](okf/003-emotion-and-delivery-control.md)
reports that exclamation marks add emphasis, ellipses create pauses, capitals stress words,
shorter sentences suit urgency, and longer flowing sentences suit calm. These are observations
about text, not extra musectl controls.

Bracketed stage directions do not work as emotion cues: OKF-003 reports that they are read
literally or dropped. musectl has no option for per-line descriptions and none for pitch.

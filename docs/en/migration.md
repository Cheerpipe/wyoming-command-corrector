# Coming from `wyoming_rapidfuzz_proxy`

[Español](../es/migracion.md) · [Back to the start](../../README.md)

This project replaces the earlier proxy. The place it takes is the same, between Home Assistant and your
speech-to-text, but it decides in a different way. The earlier one compared the whole sentence with a
long list; this one understands each part on its own, and asks Home Assistant before changing anything.

You can have both running while you compare them, and going back is as simple as choosing the previous
speech-to-text.

## Steps

1. Install the corrector with the block of the [README](../../README.md#install-it). As
   `STT_URI`, enter your **real** speech-to-text and not the earlier proxy; otherwise the text would be
   corrected twice. If both run on the same computer and the port is taken, the setup suggests another.
2. Add it to Home Assistant as a new Wyoming integration, without deleting the earlier one.
3. In your voice assistant, choose the one that ends in **with Command Corrector**, and use it for a few
   days.
4. When you are satisfied, delete the earlier integration and stop its container.

## Your sentences file

You probably don't need it any more. The earlier proxy required writing the commands with every name;
now those come from Home Assistant.

We suggest starting without it. If you miss something, copy your file to `data/en.yaml` or
`data/es.yaml`. The old sections `sentences`, `lists`, `expansion_rules` and `no_correct_patterns` are
still accepted. The log will tell you what you can delete:

- Sentences with automatic names, such as `turn on the {name}`, are left out, because those commands
  already work.
- Sentences that Home Assistant already has are repeated, and it says how many.

## Your options

| Before | Now |
|---|---|
| `STT_URI`, `HASS_URI`, `HASS_TOKEN` | The same. `./setup` keeps the token in a separate file |
| `URI` | `PORT` in `.env` |
| `LANGUAGE` | `LANGUAGES`, which accepts more than one. The language of each sentence is the one Home Assistant indicates |
| `CORRECTION_THRESHOLD` | `thresholds` in your file. It is another scale, from 0 to 1, and a higher number corrects **less**. Don't carry over the earlier value |
| `CORRECTION_THRESHOLD=0` | `MODE=off` |
| `LIMIT_SENTENCES` | It doesn't exist. What isn't recognized goes out as it came, so your language model can still answer it |
| `ALLOW_UNKNOWN` | It doesn't exist, for the same reason |
| `DEBUG_LOGGING` | `LOG_LEVEL=debug`, and `LOG_TRANSCRIPTS=true` to see the sentences |

## What you will notice

It corrects fewer sentences that weren't commands. That is on purpose: with the earlier one it was easy
for a comment to end up turning something off. In exchange, a sentence with several mistakes in the same
name may stay as it was. If it happens often with the same one, an alias in Home Assistant solves it.

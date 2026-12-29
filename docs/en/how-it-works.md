# How it works

[Español](../es/como-funciona.md) · [Back to the start](../../README.md)

This page helps you understand why it corrected one sentence and not another. To see it with your own
sentences, use `explain`. It asks your Home Assistant, but executes nothing:

```bash
docker compose exec command-corrector command-corrector explain "tern off the porch light"
```

```text
Heard:   tern off the porch light
Result:  turn off the lights in Porch
Reason:  Corrected: approximate match (97%), confirmed by Home Assistant
  action: tern off -> turn off (97%)
  area: porch -> Porch (100%)
  type: light -> light (100%)
Home Assistant: HassTurnOff, for light.string
```

## The path of a sentence

1. Home Assistant sends the audio, and it goes to your speech-to-text as it arrives, without waiting
   for the end. The text comes back.
2. **Is it already understood?** The corrector carries the same grammar as Home Assistant, with the
   names of your home. If it understands the sentence, the text goes out untouched. This takes about a
   hundredth of a second.
3. **Is it really a command?** "Don't turn off the light", "I turned off the light" or "remind me to
   turn off the light" look a lot like one, and they aren't. They go out untouched.
4. **What was meant?** The sentence is split into parts (action, name, area, value), and each one is
   compared on its own.
5. **Does Home Assistant agree?** The new sentence is sent to Home Assistant, which says what it would
   do with it, without doing it. If it wouldn't do what was meant, with the right device, the original
   goes out.

## Why by parts

"Turn on the lamp" and "turn off the lamp" are almost the same, letter by letter, and mean the
opposite. Comparing whole sentences makes that mistake sooner or later. That is why each part has its
own demands:

- **The action** allows almost nothing: only words that sound alike and couldn't be the opposite one.
- **A name** allows some mistakes, about one letter in five. Short names allow fewer.
- **A number** allows none.

The score of a sentence is the one of its **weakest part**. A perfect name can't hide a doubtful
action. If two of your devices are almost equally similar to what was heard, it doesn't choose: the
text stays as it was.

## Things that may surprise you

**"Turn of the lamp" isn't corrected.** "Of" is as close to "on" as it is to "off". No one can know which
one you said, so it doesn't guess.

**The result is shorter than what you said.** Out of "tern off the porch light please" comes "turn off
the lights in Porch". What matters is that Home Assistant does the same thing.

**"Apaga la luz" without a room never gets one.** Home Assistant knows which device you are speaking to;
the corrector doesn't. It fixes the misspelled word and adds nothing.

**Commands to open or unlock stay as they came.** An error there is a security problem. You can
[allow it](configuration.md#when-it-is-worth-changing-them).

**An open part of your automation stays as you said it.** In "add {product} to the pantry", nobody
knows which products exist, so they aren't touched. If the part is called `{area}` or `{name}`, it does
get corrected, with the names of your home. For others, you can write the values in `lists`.

**"I want to go to bed" doesn't start your automation "go to bed".** Asking for it does work: out of
"would you mind cleaning the kitchen?" comes "clean the kitchen". Telling a wish, or saying "we need to
clean", is not asking for it.

## What it knows about your home

The names, aliases, areas and floors of what you **expose to Assist**, and the sentences of your
automations. An alias counts as much as the main name, and if you said the alias, the alias comes out.

It listens for changes, so a new name is ready a few seconds after you save it, and it reviews
everything every fifteen minutes. The last version is kept in `data/cache`, so it can keep correcting if
Home Assistant is slow to start. In that case it is stricter: with nobody to confirm, it only corrects
what is very clear.

## Known limits

- Answers to an automation that asks you something (`ask_question`) can't be corrected, because Home
  Assistant doesn't tell which ones it expects. If they arrive well written, they work.
- Partial texts, the ones some screens show while you speak, go through as they are. Only the final text
  is corrected.
- Corrections have been measured with written mistakes. The ones your voice causes may be different.

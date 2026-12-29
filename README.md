# Wyoming Command Corrector

[Español](README.es.md)

Your speech-to-text (STT, the service that turns your voice into text) sometimes gets a letter
wrong, and then Home Assistant doesn't know what you asked for. This project sits between the two
and fixes the sentence before Home Assistant reads it, so more of your commands are solved at home,
quickly and without a language model.

| What your speech-to-text wrote | What Home Assistant receives |
|---|---|
| turn on the bed side lamp please | turn on Bedside lamp |
| tern off the porch light | turn off the lights in Porch |
| close the living room blinz | close Living room blinds |
| don't turn off the bedside lamp | don't turn off the bedside lamp |
| thanks | thanks |

The last two rows matter as much as the others. **When it isn't sure, it changes nothing.** A
sentence that isn't a command stays as it was, and "on" never becomes "off".

- **It learns your home by itself.** Names, aliases, areas, floors and the sentences of your
  automations come from Home Assistant, and changes there arrive in seconds.
- **It works with any speech-to-text** that uses the Wyoming protocol, in English and Spanish.
- **It only reads.** It never runs a command: Home Assistant still decides what to do.
- **If something fails, your voice still works.** The original text goes through.

## What you need

- Home Assistant with a voice assistant that already works. It is tested with version 2026.12.
- A Wyoming speech-to-text, such as Whisper, and its address.
- A computer that is always on, with **Docker** and **Git**. It has to reach Home Assistant, and
  Home Assistant has to reach it.

## Install it

Copy this block into a terminal on that computer:

```bash
git clone https://github.com/Cheerpipe/wyoming-command-corrector.git && cd wyoming-command-corrector && ./setup
```

It asks a few questions, tries each answer right away and leaves the corrector running. It needs a
token to read your home, and explains where to create it.

Then, in Home Assistant:

1. Go to **Settings → Devices & services → Add integration → Wyoming Protocol** and enter the
   address and the port that the setup showed at the end.
2. Go to **Settings → Voice assistants**, open yours and, in **Speech-to-text**, choose the one that
   ends in **with Command Corrector**.
3. In the same window, turn on **Prefer handling commands locally** if you use a language model.
   Without it, the model receives everything and the correction has little to offer.

If you change your mind, choose your previous speech-to-text again. Nothing else was changed.

## Everyday commands

Run them inside the `wyoming-command-corrector` folder.

Update it, without answering anything again:

```bash
git pull && ./setup --yes
```

See what it is doing:

```bash
docker compose logs -f
```

Ask why it would correct a sentence, or why not. Nothing is executed:

```bash
docker compose exec command-corrector command-corrector explain "tern off the porch light"
```

Stop it. Choose another speech-to-text in Home Assistant first, or your voice will not work:

```bash
docker compose down
```

Uninstall it. Afterwards you can delete the folder, the integration and the token:

```bash
docker compose down --rmi all
```

## What to expect

These are the results with invented homes and sentences that were set aside, so the program was
never adjusted to them:

| | English | Spanish |
|---|---|---|
| Commands with mistakes that were solved | 53 of 54 | 48 of 50 |
| Sentences that should do nothing and did something | 0 of 55 | 1 of 56 |
| Commands turned into the opposite | 0 | 0 |

They are written mistakes, not recordings, so your own numbers will be different. If you prefer to
see it before trusting it, choose the `observe` mode in the setup: it changes nothing and writes in
the log when it would have corrected something.

Some things it does not do:

- It doesn't correct commands that open or unlock doors, gates or garages, unless you allow it.
- It doesn't split two commands in one sentence, such as "turn off the kitchen and turn on the hall".
- It doesn't touch questions, timers or shopping lists.
- A correction adds some delay, about a sixth of a second in our tests and never more than half a
  second. Sentences that were already right take around a hundredth.

## Learn more

- [Installation](docs/en/installation.md): the token, Home Assistant, and installing by hand.
- [Configuration](docs/en/configuration.md): every option, and your own words.
- [How it works](docs/en/how-it-works.md): why it corrected this and not that.
- [Troubleshooting](docs/en/troubleshooting.md): it doesn't connect, doesn't correct, or is slow.
- [Migration](docs/en/migration.md): coming from `wyoming_rapidfuzz_proxy`.
- [Contributing](docs/en/contributing.md): testing a change or adding a language.

The project was written with a lot of help from artificial intelligence, and it is tested
accordingly.

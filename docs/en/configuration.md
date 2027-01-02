# Configuration

[Español](../es/configuracion.md) · [Back to the start](../../README.md)

Two addresses and a token are enough. Everything on this page is optional.

There are two places for settings. The file `.env` says how to connect and how to behave. The files
in `data` hold your own words.

## Options in `.env`

After changing something, apply it with:

```bash
docker compose up -d
```

| Option | Starts as | What it is for |
|---|---|---|
| `STT_URI` | | Address of your speech-to-text, such as `tcp://192.168.1.20:10300`. Required |
| `HASS_URI` | | Address of Home Assistant, as in your browser. Required |
| `PORT` | `10310` | Port where Home Assistant finds the corrector |
| `LANGUAGES` | `es,en` | Languages you speak to it |
| `MODE` | `correct` | `correct`, `observe` or `off` |
| `MAX_DELAY_MS` | `500` | The longest a correction may take, in milliseconds |
| `ALLOW_SENSITIVE_ACTIONS` | `false` | Allow correcting commands that open or unlock |
| `SEND_NAMES_TO_STT` | `false` | Send the names and phrases of your home to the speech-to-text |
| `MAX_STT_NAMES` | `200` | How many names to send at most |
| `PHRASES` | | More phrases your speech-to-text should expect, separated by commas |
| `LOG_LEVEL` | `info` | Level of what `docker compose logs` shows |
| `LOG_FILE_LEVEL` | `off` | Level of what is saved in `data/logs` |
| `LLM_LOG` | `false` | Save what your language model answered in `data/logs/llm.jsonl` |
| `CUSTOM_SENTENCES` | | Your `custom_sentences` folder of Home Assistant |

### When it is worth changing them

**`MODE=observe`** is a good way to begin. The text always goes out as it came, and the log tells when
something would have been corrected. Add `LOG_LEVEL=verbose` if you want to see the sentences.

**`MAX_DELAY_MS`** is a limit, not a delay that is always added. When the time is over, the original
text goes out. Raise it if the log often says `it was taking too long`; that happens when Home
Assistant is on a slow computer or far away.

**`ALLOW_SENSITIVE_ACTIONS`** is off because, for Home Assistant, "open" followed by the name of a lock
unlocks it. If your speech-to-text writes the command well, it works as always. This option only
decides whether a misheard one may be fixed.

**`SEND_NAMES_TO_STT`** helps some services to write your names well from the beginning, which is
better than any correction. Many ignore the list. If yours runs in the cloud, this will leave your home, so
the decision is yours:

- The names and aliases of the entities exposed to Assist. The ones you don't expose are never sent.
- The names and aliases of all your areas and floors.
- Some phrases of your automations, chosen so that among all of them they have each of their words. The open
  parts, such as `{movie}`, are not sent.

Everything is updated by itself when you change something in Home Assistant.

**`PHRASES`** is for what is still written wrong, such as a nickname that is not in Home Assistant:
`feed Pickles,patio lights`. Write the phrase as you would say it, and only add the ones that are understood
wrong, because with too many your speech-to-text may hear them where nobody said them. They are sent even if
`SEND_NAMES_TO_STT` is off.

`./setup` asks about both. If it is already installed, answer that you don't want to keep the settings.

**`LOG_LEVEL` and `LOG_FILE_LEVEL`** are explained [below](#the-log), and so is
[`LLM_LOG`](#what-your-language-model-answers).

**`CUSTOM_SENTENCES`** is for those who write their own sentences in Home Assistant's
`custom_sentences` folder. Home Assistant doesn't share them in any other way. The folder has to be
reachable from the computer of the corrector, and it is only read. They can use the rules of Home
Assistant, such as `<turn>`. Sentences created in automations don't need this: they arrive by
themselves.

If you don't use the `compose.yaml` of the project, there are a few more: `HASS_TOKEN_FILE` is the
file with the token, or `HASS_TOKEN` the token itself; `URI` is where the corrector listens
(`tcp://0.0.0.0:10310`); `DATA_DIR` is the folder of your files (`/data`), and `HASS_SENTENCES_DIR` the
place where you mounted `custom_sentences`.

## The log

There are two logs, and each one has its level. `LOG_LEVEL` decides what you see with
`docker compose logs`. `LOG_FILE_LEVEL` decides what is saved in `data/logs/command-corrector.jsonl`, which
is kept even if you update the container or create it again.

| Level | What it writes |
|---|---|
| `off` | Nothing. Only for the file |
| `error`, `warning` | Only problems |
| `info` | Also what happened with each sentence and how long it took, without telling what was said |
| `verbose` | Also the sentence that came in, each step of the decision and what went out |
| `debug` | Also the details of the libraries, for programmers |

With `verbose` you can find out why a sentence ended up in your language model:

```text
INFO    Corrected: approximate match (97%), confirmed by Home Assistant, 162 ms
  in:  'ensiende la lus del belador' (language: es)
     1 ms  grammar: does not understand it
     2 ms  action: 'ensiende' -> 'enciende' (97%)
     4 ms  candidates: 'enciende Velador' (97%)
     4 ms  name: 'belador' -> 'Velador' (99%)
     4 ms  type: 'luz' -> 'luz' (99%)
     4 ms  asking Home Assistant about both sentences, without running them
   162 ms  Home Assistant, 'ensiende la lus del belador': does not understand it
   162 ms  Home Assistant, 'enciende Velador': HassTurnOn, for light.velador
  out: 'enciende Velador'
```

To collect data for a few days and look at it later, the easiest way is to keep the console quiet and save
everything in the file:

```bash
LOG_LEVEL=info
LOG_FILE_LEVEL=verbose
```

The file has one JSON object per line, easy to read for other programs. Besides the steps, each sentence
has `outcome` and `reason` (what was decided and why), `understood_locally` (whether Home Assistant can
handle the text that went out without a language model), `took_ms` (the time of the corrector) and `stt_ms`
(the time of your speech-to-text since the audio ended). If it answered before the audio ended, which is the
fastest case, `stt_early` is `true` and `stt_ms` is `null`. When the file reaches 5 MB it starts a new one
and keeps the previous five, so it never takes more than 30 MB.

### What your language model answers

With `LLM_LOG=true`, the sentences that your language model answered are also saved, and only those, in
`data/logs/llm.jsonl`. It works by itself, whatever the two levels say.

`understood_locally` is a prediction. This is what really happened: once Home Assistant has answered, it
tells the corrector who did it. That is how sentences appear here that could be understood but were left to
the model, such as many questions. It is done afterwards and on its own, so no sentence waits for it.

Each line has the same data as in the other file, and also:

| Field | What it says |
|---|---|
| `answered_by` | The agent that answered. `null` if Home Assistant could not tell, and then it is a guess |
| `actions` | What the model did, such as `HassTurnOn`, and with which data |
| `answer` | What it said |
| `answer_ms` | How long it took, from the moment the sentence went out |

Look first at the ones with `actions`: if the model turned on a light, that sentence could be solved
without it. Depending on the case, the fix is an alias in Home Assistant, or a replacement, a synonym or a
sentence in [your own words](#your-words). Only what was said by voice through the corrector is saved, not
what you write in the app.

**Take care of these files.** With `verbose` or `debug` the first one has everything that was said to your
assistant and the names of your home, and `llm.jsonl` always has what was said and what was answered. They
never include your token, only their owner can read them and they don't leave your computer, but think about
it before sharing them. To delete them, remove the `data/logs` folder and restart the container.

## Your words

The first time it starts, the corrector creates a file per language: `data/en.yaml` and
`data/es.yaml`. Each one explains itself, and everything in it is turned off. Most people never need
to touch them.

They are meant for what only you know: a family expression, or a mistake that your speech-to-text
always repeats. To turn on an example, delete the `#` and the space after it, also in the title of the
section:

```yaml
replacements:
  "lamb": "lamp"

never_correct: ["play", "ask"]
```

| Section | What it is for |
|---|---|
| `replacements` | Mistakes that your speech-to-text always repeats |
| `aliases` | Other names for your things, if you can't add them in Home Assistant |
| `synonyms` | Other ways of saying an action or a kind of device |
| `sentences` | Whole sentences |
| `lists` | Values for the open parts of your automation sentences, such as `{pet}` |
| `never_correct` | Words that leave the sentence untouched |
| `thresholds` | How similar something has to be |

Changes apply a few seconds after you save. If something is badly written, that entry is left out and
the log says in which line; the rest works. If the whole file can't be read, the previous version stays
in use.

**When you can, add an alias in Home Assistant instead.** It is useful for both, and you keep it in one
place.

The corrector may write a sentence perfectly and still need Home Assistant to know what to do with it.
A new sentence needs an automation, a custom sentence, or an `out` with a command that Home Assistant
already understands.

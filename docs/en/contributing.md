# Contributing

[Español](../es/contribuir.md) · [Back to the start](../../README.md)

Thank you for wanting to help. The most useful thing you can bring is a sentence that was corrected
badly, or that should have been corrected, written with invented names.

**Nothing from a real home goes into the repository**: no names, addresses, tokens, recordings or
sentences. The tests use invented homes. What you want to try with your own goes in `tests/private/`,
which Git ignores.

## Testing a change

You need [uv](https://docs.astral.sh/uv/), which also takes care of Python. One command formats, checks and
tests everything:

```bash
scripts/check --fix
```

Before each commit, this one looks for private data. If you write your own words in
`tests/private/words.txt`, one per line, it looks for them too:

```bash
scripts/check-private
```

To measure how well it corrects:

```bash
uv run python tests/accuracy.py
uv run python tests/accuracy.py --reserved
```

The first one shows every failure. The second one only gives totals, and that is on purpose: those
sentences are reserved to know the truth. If you read them to adjust the program, they stop being useful.
The [explanation of the sets](../../tests/datasets/README.md) has the details.

These need Docker. The first two lines test the image, and the last one checks the commands against a
disposable Home Assistant:

```bash
docker build -t wyoming-command-corrector:test .
uv run pytest -m container
uv run pytest -m contract
```

## Rules a change has to respect

- When there is an error, a delay or a doubt, the original text goes out.
- An action is never turned into its opposite.
- Only the final text changes. The audio, partial texts and unknown events go through as they came.
- With Home Assistant, it only reads. Commands that run or change something are forbidden, in the tests
  too.
- The goals are not lowered, and difficult sentences are not deleted to reach them.

The code, its comments and the commits are written in English, with
[Conventional Commits](https://www.conventionalcommits.org). The guides are written in English and
Spanish, for people who use Home Assistant and don't program.

## Finding your way around

The [design](../diseno.md), in Spanish, explains the decisions. In `src/command_corrector`:

| Folder | What is there |
|---|---|
| `engine` | Splits the sentence, compares and decides. It has no network and no files |
| `languages` | What each language needs: verbs, sounds and sentences that aren't commands |
| `catalog` | The picture of the home and its indexes |
| `hass` | Reading Home Assistant |
| `wyoming` | The proxy |
| `user_config` | The files in `data` |
| `service.py` | The order of the steps, and the time limit |

## Adding a language

1. Copy `languages/en.yaml` with the code of the new language, and translate its contents. The verbs and
   colors that Home Assistant already publishes come from its official data; write only what is missing.
   Pay attention to `sounds`, the letters that are confused in your language, and to `guards`, the
   sentences that look like a command and aren't.
2. Add the code to `AVAILABLE`, in `languages/__init__.py`.
3. Write the template of its file in `user_config/templates`.
4. Create `tests/datasets/<code>` with an invented home, at least 150 commands with mistakes and 150
   sentences that must not change, and set 30 % aside **before** adjusting anything.
5. Measure it. A language is published when it reaches the same goals as the others, because half
   support is worse than none.

The engine shouldn't need changes. If your language can't be expressed with the file, open an issue to
talk about it.

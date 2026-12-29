# Phrase sets

Each language has an invented home (`home.yaml`) and two files of phrases:

- `tuning.yaml` holds the phrases used while adjusting the engine.
- `reserved.yaml` holds 30 % of every group, drawn at random before the engine existed. Please do
  not read it to adjust the engine; otherwise we would be preparing it for the exam and not for
  real use. The harness shows only its totals.

Under `commands`, each line is `what was heard => a sentence that means what was said`. Under
`keep`, every phrase must leave exactly as it came in.

| Group | Contents |
|---|---|
| `letters`, `spaces`, `split`, `areas`, `others` | Commands with letter, sound and spacing mistakes |
| `extra` | Commands with extra words |
| `room` | Commands that depend on the speaker's room |
| `triggers`, `wildcards` | Automation sentences, with and without open parts |
| `correct` | Well-written commands |
| `chat`, `other_devices` | Conversation, and commands for things this home does not have |
| `open_wildcards` | Open parts that must stay as they were said |
| `danger`, `danger_misheard` | Negations, past, conditions, reminders and questions |
| `sensitive` | Misheard commands that would unlock or open something |

Measure with `uv run python tests/accuracy.py`, and add `--reserved` for the reserved phrases.

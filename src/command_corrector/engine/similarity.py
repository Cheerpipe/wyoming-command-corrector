"""How much two names resemble each other, letter by letter and by sound."""

from collections import defaultdict
from dataclasses import dataclass

from rapidfuzz.distance import Levenshtein

from .text import Sounds, Token

CONFUSABLE_COST = 0.35  # two sounds that speech-to-text often swaps
VOWEL_COST = 0.6
DOUBLED_COST = 0.3
PLURAL_COST = 0.5
VOWELS = frozenset("aeiou")
# At least half of every word has to be there; otherwise it is another word.
WORD_LIMIT = 0.5


@dataclass(frozen=True, slots=True)
class Key:
    """A name or a stretch of a sentence, prepared to be compared."""

    fold: str  # without spaces
    sound: str  # word by word, without spaces
    joined: str  # sound of all the words written together
    word_at: tuple[int, ...]  # word each letter of `sound` belongs to
    word_sizes: tuple[int, ...]
    numbers: tuple[int, ...]
    letter_at: tuple[int, ...] = ()  # the same as `word_at` for the letters of `fold`
    letter_sizes: tuple[int, ...] = ()


def make_key(tokens: tuple[Token, ...], sounds: Sounds) -> Key:
    joined = "".join(t.fold for t in tokens)
    return Key(
        joined,
        "".join(t.sound for t in tokens),
        sounds.of(joined) if len(tokens) > 1 else tokens[0].sound if tokens else "",
        tuple(n for n, t in enumerate(tokens) for _ in t.sound),
        tuple(len(t.sound) for t in tokens),
        tuple(sorted(t.number for t in tokens if t.number is not None)),
        tuple(n for n, t in enumerate(tokens) for _ in t.fold),
        tuple(len(t.fold) for t in tokens),
    )


def compare(heard: Key, name: Key, sounds: Sounds, *, word_limit: float = WORD_LIMIT) -> float:
    """Return a similarity from 0 to 1. Numbers admit no difference at all."""
    if heard.numbers != name.numbers or not heard.sound or not name.sound:
        return 0.0
    if heard.fold == name.fold:
        return 1.0
    if heard.sound == name.sound:
        return 0.99
    best = _alike(heard.sound, name.sound, name.word_at, name.word_sizes, sounds, word_limit)
    # A mistyped letter may change the sound a lot: "tecjo" for "techo".
    best = max(
        best,
        _alike(heard.fold, name.fold, name.letter_at, name.letter_sizes, sounds, word_limit),
    )
    if heard.joined != heard.sound or name.joined != name.sound:
        size = len(name.joined)
        # Joining words hides which one differs, so it is only for words split in another place.
        if len(heard.word_sizes) != len(name.word_sizes):
            whole = _alike(heard.joined, name.joined, (0,) * size, (size,), sounds, word_limit)
            best = max(best, whole - 0.02)
    return min(best, 0.98)


def _alike(
    heard: str,
    wanted: str,
    word_at: tuple[int, ...],
    word_sizes: tuple[int, ...],
    sounds: Sounds,
    word_limit: float,
) -> float:
    if heard == wanted:
        return 0.98
    total = 0.0
    by_word: defaultdict[int, float] = defaultdict(float)
    last = len(wanted) - 1
    for edit in Levenshtein.editops(heard, wanted):
        kind, source, target = edit.tag, edit.src_pos, edit.dest_pos
        if kind == "replace":
            cost = _replace_cost(heard[source], wanted[target], sounds)
        elif kind == "insert":
            cost = _extra_cost(wanted, target)
        else:
            cost = _extra_cost(heard, source)
        total += cost
        by_word[word_at[min(target, last)]] += cost
    worst = max(cost / max(word_sizes[word], 2) for word, cost in by_word.items())
    if worst > word_limit:
        return 0.0
    # The weakest word limits the score, so a long name cannot hide a different word.
    return min(1 - total / max(len(heard), len(wanted)), 1 - worst / 2)


def _replace_cost(heard: str, wanted: str, sounds: Sounds) -> float:
    if (heard, wanted) in sounds.confusable:
        return CONFUSABLE_COST
    if heard in VOWELS and wanted in VOWELS:
        return VOWEL_COST
    return 1.0


def _extra_cost(text: str, position: int) -> float:
    letter = text[position]
    if letter in {text[position - 1 : position], text[position + 1 : position + 2]}:
        return DOUBLED_COST
    if letter == "s" and position == len(text) - 1:
        return PLURAL_COST
    return 1.0

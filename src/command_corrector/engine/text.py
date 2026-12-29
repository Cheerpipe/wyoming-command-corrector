"""Splitting a sentence into comparable words without losing the original."""

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache

_WORD = re.compile(r"\d+(?:[.,]\d+)?|%|[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)


def fold(text: str) -> str:
    """Lowercase and drop accents and apostrophes. Only for comparing, never for writing."""
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c) and c not in "'’")


class Sounds:
    """Gives words that sound alike the same spelling, with the rules of one language."""

    def __init__(self, rules: Iterable[tuple[str, str]], confusable: Iterable[str]) -> None:
        self._rules = [(re.compile(pattern), replacement) for pattern, replacement in rules]
        self.confusable = frozenset(
            pair for text in confusable for pair in ((text[0], text[1]), (text[1], text[0]))
        )
        self.of = lru_cache(maxsize=16384)(self._of)

    def _of(self, word: str) -> str:
        """Return the sound of a word already folded."""
        result = word
        for pattern, replacement in self._rules:
            result = pattern.sub(replacement, result)
        return result or word


@dataclass(frozen=True, slots=True)
class Token:
    """A word of the sentence, with its place in the original text."""

    text: str  # as it came, in lowercase and with accents
    fold: str
    sound: str
    start: int
    end: int
    number: int | None = None

    @property
    def is_percent(self) -> bool:
        return self.text == "%"


@dataclass(frozen=True, slots=True)
class Numbers:
    """The number words of a language, from 0 to 100."""

    units: Mapping[str, int]
    tens: Mapping[str, int]
    joiners: frozenset[str]


def tokenize(text: str, sounds: Sounds, numbers: Numbers) -> tuple[Token, ...]:
    """Split a text into tokens; a number, written in any way, becomes a single token."""
    text = unicodedata.normalize("NFC", text)
    words = []
    for match in _WORD.finditer(text):
        word = match.group().lower()
        folded = fold(word)
        words.append(Token(word, folded, sounds.of(folded), match.start(), match.end()))
    return tuple(_join_numbers(words, numbers))


def _join_numbers(words: list[Token], numbers: Numbers) -> Iterable[Token]:
    position = 0
    while position < len(words):
        word = words[position]
        if word.text.isdecimal():
            yield _number(int(word.text), word, word)
        elif word.fold in numbers.tens:
            value, last = numbers.tens[word.fold], position
            following = position + 1
            if following < len(words) and words[following].fold in numbers.joiners:
                following += 1
            if (
                value < 100
                and value % 10 == 0
                and following < len(words)
                and 1 <= numbers.units.get(words[following].fold, 0) <= 9
            ):
                value, last = value + numbers.units[words[following].fold], following
            yield _number(value, word, words[last])
            position = last
        elif word.fold in numbers.units:
            yield _number(numbers.units[word.fold], word, word)
        else:
            yield word
        position += 1


def _number(value: int, first: Token, last: Token) -> Token:
    digits = str(value)
    return Token(digits, digits, digits, first.start, last.end, value)

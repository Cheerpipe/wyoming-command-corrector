"""Signs that a sentence is not an order, although it looks like one."""

from dataclasses import dataclass

from ..languages import LanguagePack
from .text import Token, fold


@dataclass(frozen=True, slots=True)
class Guard:
    """A sign and the words that carry it."""

    words: tuple[str, ...]  # folded

    def excused_by(self, text_words: frozenset[str]) -> bool:
        """A name or a sentence of the home may contain these words: "do not disturb"."""
        return all(word in text_words for word in self.words)


def find_guards(text: str, tokens: tuple[Token, ...], pack: LanguagePack) -> tuple[Guard, ...]:
    """Look at the sentence with its accents: "apague" may be an order, "apagué" never is."""
    found = [
        Guard((token.fold,))
        for token in tokens
        if token.text not in pack.guard_allowed
        and (
            token.fold in pack.guard_words
            or token.text in pack.guard_accented
            or (len(token.fold) >= 5 and token.sound in pack.guard_sounds)
        )
    ]
    folded = fold(text)
    found += [
        Guard(tuple(word.fold for word in pack.tokenize(match.group())))
        for pattern in pack.guard_patterns
        if (match := pattern.search(folded))
    ]
    return tuple(found)

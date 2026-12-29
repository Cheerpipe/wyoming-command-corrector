"""The phrases of the automations that are worth telling to a speech-to-text."""

from collections.abc import Iterable

from .templates import SLOT, TemplateError, expand

VARIANTS = 500


def phrases_of(templates: Iterable[str]) -> list[str]:
    """Return a few phrases that have, among all of them, every word of the templates.

    Nobody has to decide which words are rare: the speech-to-text already knows the others, and
    a short list is enough because one example of each word helps with the rest of the variants.
    """
    found: list[str] = []
    for template in templates:
        try:
            texts, _ = expand(template, VARIANTS)
        except TemplateError:
            continue  # the index has already warned about it
        # What goes in an open part, such as {movie}, is not known.
        pieces = {" ".join(piece.split()) for text in texts for piece in SLOT.split(text)[::2]}
        words = {piece: frozenset(piece.casefold().split()) for piece in pieces if piece}
        missing = frozenset[str]().union(*words.values())
        while missing:
            best = min(words, key=lambda p: (-len(words[p] & missing), len(p), p))
            found.append(best)
            missing -= words[best]
    return list(dict.fromkeys(found))

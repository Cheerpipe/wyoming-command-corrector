"""What each word of a sentence can mean, apart from names and actions."""

from rapidfuzz.distance import Levenshtein

from ..catalog.index import HomeIndex
from .similarity import compare, make_key
from .text import Token, fold
from .verbs import VerbFinder, phrase_at

MARGIN = 0.05  # how far the best answer must be from the second one
TYPE_SCORE = 0.75
ASPECT_SCORE = 0.8


class Vocabulary:
    """Recognizes types, aspects, colors and words that cannot be ignored."""

    def __init__(self, index: HomeIndex, verbs: VerbFinder) -> None:
        self._index = index
        self._pack = index.pack
        self._verbs = verbs

    def is_meaningful(self, word: Token) -> bool:
        """Tell whether dropping a word would change what was asked."""
        pack = self._pack
        if (
            word.number is not None
            or word.fold in pack.distinctive
            or word.fold in pack.conjunctions
            or word.fold in pack.colors
            or word.sound in self._index.vocabulary
            or self._verbs.is_verb(word)
        ):
            return True
        if len(word.fold) < 4:
            return False
        known = (*self._index.vocabulary, *(pack.sounds.of(w) for w in pack.distinctive))
        return any(
            abs(len(other) - len(word.sound)) <= 2
            and Levenshtein.normalized_similarity(word.sound, other, score_cutoff=0.75)
            for other in known
        )

    def is_of_a_sentence(self, word: Token) -> bool:
        """Tell whether a word belongs to some automation, so it was not said by chance."""
        return word.sound in self._index.sentence_sounds

    def free_words(self, rest: tuple[Token, ...]) -> frozenset[int]:
        """Return the places of courtesies and of words that only join the others."""
        free: set[int] = set()
        for place, word in enumerate(rest):
            size = max(
                phrase_at(rest, place, self._pack.courtesy),
                phrase_at(rest, place, self._pack.please),
            )
            free.update(range(place, place + size))
            if word.fold in self._pack.skip_words or word.fold in self._pack.particles:
                free.add(place)
        return frozenset(free)

    def type_of(self, word: Token) -> tuple[str, str | None, float, str] | None:
        """Return the domain, device class and score of a word such as "lights"."""
        sounds = self._pack.sounds
        best: tuple[str, str | None, float, str] | None = None
        heard = make_key((word,), sounds)
        for known in self._pack.types:
            if known.word == word.fold:
                return known.domain, known.device_class, 1.0, known.word
            sound = sounds.of(known.word)
            if abs(len(sound) - len(word.sound)) > 1 or " " in known.word:
                continue
            score = compare(heard, make_key(self._pack.tokenize(known.word), sounds), sounds)
            enough = TYPE_SCORE if len(known.word) >= 4 else 0.97
            if score >= enough and (best is None or score > best[2]):
                best = known.domain, known.device_class, score, known.word
        return best

    def aspect_of(self, word: Token) -> str | None:
        if exact := self._pack.aspects.get(word.fold):
            return exact
        if len(word.fold) < 5:
            return None
        sounds = self._pack.sounds
        heard = make_key((word,), sounds)
        for known, aspect in self._pack.aspects.items():
            if compare(heard, make_key(self._pack.tokenize(known), sounds), sounds) >= 0.8:
                return aspect
        return None

    def color_of(self, word: Token) -> str | None:
        if exact := self._pack.colors.get(word.fold):
            return exact
        if len(word.fold) < 4:
            return None
        sounds = self._pack.sounds
        heard = make_key((word,), sounds)
        scored = sorted(
            (
                (compare(heard, make_key(self._pack.tokenize(color), sounds), sounds), color)
                for color in self._pack.colors.values()
            ),
            reverse=True,
        )
        best, second = scored[0], scored[1]
        return best[1] if best[0] >= 0.8 and best[0] - second[0] >= MARGIN else None

    def written(self, word: str) -> str:
        return next((w for w in ("lámpara", "lámparas") if fold(w) == word), word)

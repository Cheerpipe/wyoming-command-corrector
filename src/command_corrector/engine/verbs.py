"""Finding the action of a sentence. An action is never guessed."""

from collections import defaultdict
from dataclasses import dataclass

from ..languages import LanguagePack, Phrase, VerbForm
from .similarity import compare, make_key
from .text import Token

EXACT, SAME_SOUND, NEARLY, SPLIT = 1.0, 0.97, 0.93, 0.95
# A longer verb admits one swapped sound ("apaja"), never a different letter ("paga").
_NEARLY_LIMIT = 0.36
_LONG_VERB = 5
LONGEST_PHRASE = 7  # words, as in "would you be so kind as to"
_FIRST_WORDS = 6  # an order starts early; further on, a verb is probably part of a story


@dataclass(frozen=True, slots=True)
class Action:
    """The verb of the sentence and the words that are left around it."""

    names: frozenset[str]
    heard: str
    score: float
    needs_request: bool
    before: tuple[Token, ...]
    rest: tuple[Token, ...]
    start: int  # first and last token used, to repair the sentence in place
    end: int
    form: VerbForm


@dataclass(frozen=True, slots=True)
class Doubt:
    """A verb was heard, but it is not an order or it could be two opposite ones."""

    reason: str


class VerbFinder:
    def __init__(self, pack: LanguagePack) -> None:
        self._pack = pack
        self._by_words: dict[str, list[VerbForm]] = defaultdict(list)
        self._by_sound: dict[str, list[VerbForm]] = defaultdict(list)
        self._written: set[str] = set()
        for form in pack.forms:
            joined = "".join(form.words)
            sound = "".join(pack.sounds.of(word) for word in form.words)
            self._by_words[joined].append(form)
            self._by_sound[sound].append(form)
            if form.particle:
                self._by_words[joined + form.particle].append(form)
            self._written.add(form.text.lower())
        self._keys = {
            sound: make_key(pack.tokenize(" ".join(forms[0].words)), pack.sounds)
            for sound, forms in self._by_sound.items()
        }
        self._longest = max(len(form.words) for form in pack.forms)
        # Only orders can be glued to the next word: "apagala lámpara", "turnoff the lamp".
        self._glued = sorted(
            {
                "".join(form.words) + (form.particle or "")
                for form in pack.forms
                if not form.needs_request
            },
            key=len,
            reverse=True,
        )

    def is_verb(self, token: Token) -> bool:
        """Tell whether a word is, exactly, some action."""
        return token.fold in self._by_words and token.fold not in self._pack.not_actions

    def _is_order_alone(self, token: Token) -> bool:
        if token.fold in self._pack.not_actions:
            return False
        exact = any(form.words == (token.fold,) for form in self._by_words.get(token.fold, []))
        return exact or bool(self._sounds_like((token,))[0])

    def find(self, tokens: tuple[Token, ...]) -> Action | Doubt | None:
        for start in range(min(len(tokens), self._asking(tokens) + _FIRST_WORDS)):
            # Two words may be one split in half ("en ciende"), so longer stretches go first.
            for size in range(min(max(2, self._longest), len(tokens) - start), 0, -1):
                found = self._at(tokens, start, size)
                if found is not None:
                    return found
            if (found := self._glued_at(tokens, start)) is not None:
                return found
        return None

    def _asking(self, tokens: tuple[Token, ...]) -> int:
        """Return how many words are only a way of asking: "please do me a favor and"."""
        known = self._pack.request_prefixes | self._pack.courtesy
        place = 0
        while size := phrase_at(tokens, place, known):
            place += size
        return place

    def _at(self, tokens: tuple[Token, ...], start: int, size: int) -> Action | Doubt | None:
        words = tokens[start : start + size]
        if any(word.number is not None or word.is_percent for word in words):
            return None
        joined = "".join(word.fold for word in words)
        if size == 1 and joined in self._pack.not_actions:
            return None
        forms = self._by_words.get(joined, [])
        whole = [
            form
            for form in forms
            if form.particle and joined.endswith(form.particle) and "".join(form.words) != joined
        ]
        spaced = [form for form in forms if form not in whole and len(form.words) == size]
        split = [form for form in forms if form not in whole and len(form.words) != size]
        if size == 1 and self._is_past(words[0]):
            return Doubt("past tense") if forms or self._sounds_like(words)[0] else None
        if size > 1 and not spaced and self._is_order_alone(words[0]):
            return None  # "apaga la" is not "apágala": the first word is enough
        if split and self._pack.are_opposite(
            {form.action for form in split},
            {form.action for form in self._by_words.get(words[-1].fold, [])},
        ):
            return Doubt("it could be the opposite action")  # "des activa"
        score = EXACT
        if spaced:
            forms = spaced
        elif split or whole:
            forms, score = split or whole, SPLIT
        else:
            forms, score = self._sounds_like(words)
        if not forms:
            return None
        return self._decide(tokens, start, start + size, forms, score, whole=bool(whole))

    def _sounds_like(self, words: tuple[Token, ...]) -> tuple[list[VerbForm], float]:
        sound = "".join(word.sound for word in words)
        if len(sound) < 3:
            return [], 0.0
        same = self._by_sound.get(sound, [])
        if same:
            return same, SAME_SOUND
        if len(sound) < _LONG_VERB:
            return [], 0.0
        heard = make_key(words, self._pack.sounds)
        near: list[VerbForm] = []
        for other, key in self._keys.items():
            if abs(len(other) - len(sound)) > 1 or len(other) < _LONG_VERB:
                continue
            likeness = compare(heard, key, self._pack.sounds)
            if (1 - likeness) * max(len(other), len(sound)) <= _NEARLY_LIMIT:
                near += self._by_sound[other]
        return near, NEARLY

    def _is_past(self, word: Token) -> bool:
        """Tell whether an accented ending says that it already happened ("apagé", "ensendí")."""
        endings = self._pack.past_endings
        return bool(endings) and word.text.endswith(endings) and word.text not in self._written

    def _decide(
        self,
        tokens: tuple[Token, ...],
        start: int,
        end: int,
        forms: list[VerbForm],
        score: float,
        *,
        whole: bool = False,
        rest: tuple[Token, ...] | None = None,
    ) -> Action | Doubt | None:
        before = tokens[:start]
        rest = tokens[end:] if rest is None else rest
        heard = " ".join(word.text for word in tokens[start:end])
        with_particle = [form for form in forms if form.particle]
        if with_particle and not whole:
            found = self._particle(rest, {form.particle for form in with_particle})
            if isinstance(found, Doubt):
                return found
            if found is None:
                forms = [form for form in forms if not form.particle]
            else:
                particle = rest[found].fold
                rest = rest[:found] + rest[found + 1 :]
                forms = [form for form in with_particle if form.particle == particle]
                heard = f"{heard} {particle}"
        if not forms:
            return None
        names = frozenset(form.action for form in forms)
        if self._pack.are_opposite(names, names):
            return Doubt("two opposite actions")
        if start and self._could_be_opposite(tokens[start - 1], tokens[start:end], names):
            return Doubt("it could be the opposite action")
        needs = all(form.needs_request for form in forms) or (
            score == NEARLY and any(form.needs_request for form in forms)
        )
        plain = [form for form in forms if not form.needs_request]
        return Action(names, heard, score, needs, before, rest, start, end - 1, (plain or forms)[0])

    def _particle(self, rest: tuple[Token, ...], wanted: set[str | None]) -> int | Doubt | None:
        """Find the "on" or "off" that belongs to the verb, next to it or at the end."""
        pack = self._pack
        if not rest:
            return None
        if rest[0].fold in pack.doubtful_particles:
            return Doubt("it is not clear if it was on or off")
        places = [n for n, word in enumerate(rest) if word.fold in pack.particles]
        if not places:
            return None
        last = places[-1]
        after = rest[last + 1 :]
        at_end = len(after) <= 3 and not any(
            word.fold in pack.skip_words or word.number is not None for word in after
        )
        if places[0] == 0:
            if at_end and last != 0 and rest[last].fold != rest[0].fold:
                return Doubt("both on and off were heard")
            return 0 if rest[0].fold in wanted else None
        if not at_end:
            return None
        if len({rest[place].fold for place in places}) > 1:
            return Doubt("both on and off were heard")
        return last if rest[last].fold in wanted else None

    def _could_be_opposite(
        self, previous: Token, verb: tuple[Token, ...], names: frozenset[str]
    ) -> bool:
        """Tell whether the word before completes the opposite verb: "des activa"."""
        if previous.fold in self._pack.skip_words or (previous.fold,) in self._pack.courtesy:
            return False
        heard = make_key((previous, *verb), self._pack.sounds)
        return any(
            self._pack.are_opposite(names, {form.action for form in self._by_sound[sound]})
            and compare(heard, key, self._pack.sounds) >= 0.75
            for sound, key in self._keys.items()
            if len(sound) > len("".join(word.sound for word in verb))
        )

    def _glued_at(self, tokens: tuple[Token, ...], start: int) -> Action | Doubt | None:
        word = tokens[start]
        if word.fold in self._pack.not_actions or self._is_past(word):
            return None
        for text in self._glued:
            remaining = word.fold[len(text) :]
            if len(text) < 4 or not word.fold.startswith(text) or not remaining:
                continue
            if remaining not in self._pack.skip_words and len(remaining) < 3:
                continue
            tail = self._pack.tokenize(remaining)
            tail = tuple(
                Token(t.text, t.fold, t.sound, word.start + len(text), word.end, t.number)
                for t in tail
            )
            forms = [f for f in self._by_words[text] if not f.needs_request]
            whole = [f for f in forms if f.particle and "".join(f.words) != text]
            return self._decide(
                tokens,
                start,
                start + 1,
                whole or forms,
                SPLIT,
                whole=bool(whole),
                rest=(*tail, *tokens[start + 1 :]),
            )
        return None


def phrase_at(tokens: tuple[Token, ...], place: int, phrases: frozenset[Phrase]) -> int:
    """Return how many words of the longest known phrase start here."""
    for size in range(min(LONGEST_PHRASE, len(tokens) - place), 0, -1):
        if tuple(word.fold for word in tokens[place : place + size]) in phrases:
            return size
    return 0

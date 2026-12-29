"""Complete sentences: the ones of automations, custom sentences and the user's file."""

from collections.abc import Iterable

from ..catalog.index import HomeIndex, Name, NameTable, OpenSentence, Sentence, is_sensitive_text
from ..catalog.templates import SLOT
from ..user_config.models import Thresholds
from .candidate import Candidate
from .decision import Check, CheckKind, PartMatch
from .similarity import compare, make_key
from .text import Token, fold
from .verbs import Action, VerbFinder, phrase_at
from .vocabulary import MARGIN

SENTENCE_WORD_LIMIT = 0.4


class SentenceReader:
    """Reads a whole sentence as one that Home Assistant is waiting for."""

    def __init__(self, index: HomeIndex, verbs: VerbFinder, limits: Thresholds) -> None:
        self._index = index
        self._pack = index.pack
        self._verbs = verbs
        self._limits = limits

    def complete(self, tokens: tuple[Token, ...]) -> Iterable[Candidate]:
        minimum = self._limits.sentence - MARGIN
        seen: set[str] = set()
        for words in dict.fromkeys((tokens, self._trim(tokens))):
            if not words:
                continue
            key, full = self._index.keys(words)
            for sentence, score in self._index.sentences.find(
                key, full, minimum, word_limit=SENTENCE_WORD_LIMIT
            ):
                if sentence.output in seen or not self._same_verbs(words, sentence.words):
                    continue
                if len(sentence.key.sound) < 6 and score < 0.97:
                    continue
                if score < 1 and self._index.is_other_word(words, sentence.full):
                    continue
                seen.add(sentence.output)
                heard = " ".join(word.text for word in words)
                yield Candidate(
                    sentence.output,
                    score,
                    score,
                    (PartMatch("sentence", heard, sentence.output, round(score, 3)),),
                    _sentence_check(sentence),
                    frozenset(word.fold for word in sentence.words),
                    self.is_sensitive(sentence.output),
                )

    def with_open_parts(self, tokens: tuple[Token, ...]) -> Iterable[Candidate]:
        if self._index.open_sentences:
            words = self._trim(tokens)
            for sentence in self._index.open_sentences:
                yield from self.fit(sentence, words, None)

    def fit(
        self, sentence: OpenSentence, tokens: tuple[Token, ...], original: str | None
    ) -> Iterable[Candidate]:
        """Fit the words to `literal {slot} literal`. With `original`, only slots may change."""
        pieces = sentence.pieces
        slots = [piece for piece in pieces if isinstance(piece, str)]
        if len(slots) != 1 or len(tokens) < len(pieces):
            return  # with several open parts there is no single way of splitting the sentence
        place = pieces.index(slots[0])
        head = pieces[0] if place == 1 else ()
        tail = pieces[-1] if place < len(pieces) - 1 else ()
        if isinstance(head, str) or isinstance(tail, str):
            return
        start, end = len(head), len(tokens) - len(tail)
        if start >= end:
            return
        score = 1.0
        parts = []
        for heard, wanted in ((tokens[:start], head), (tokens[end:], tail)):
            if not wanted:
                continue
            if sum(len(word.fold) for word in wanted) < 4 and [w.fold for w in heard] != [
                w.fold for w in wanted
            ]:
                return
            likeness = self._literal(heard, wanted)
            if likeness < self._limits.sentence:
                return
            score = min(score, likeness)
            said, written = (" ".join(w.text for w in words) for words in (heard, wanted))
            parts.append(PartMatch("literal", said, written, round(likeness, 3)))
        middle = tokens[start:end]
        content, slot_score = self._slot(slots[0], middle)
        if content is None:
            if original is not None or score == 1.0:
                return
            if self._pack.slot_kinds.get(fold(slots[0])) or slots[0] in self._index.lists:
                return  # it should be something known, and it is not
            content, slot_score = " ".join(word.text for word in middle), 1.0
        parts.append(
            PartMatch("open part", " ".join(w.text for w in middle), content, round(slot_score, 3))
        )
        if original is not None and score >= 0.99:
            text = original[: middle[0].start] + content + original[middle[-1].end :]
        else:
            text = SLOT.sub(lambda _: content, sentence.text)
        score = min(score, slot_score)
        yield Candidate(
            text,
            score,
            score,
            tuple(parts),
            _sentence_check(sentence),
            frozenset(w.fold for w in self._pack.tokenize(text)),
            self.is_sensitive(sentence.text),
        )

    def is_sensitive(self, text: str) -> bool:
        """Tell whether a sentence may open something delicate. Closing it is always fine."""
        if not is_sensitive_text(text, self._pack):
            return False
        action = self._verbs.find(self._pack.tokenize(text))
        return not isinstance(action, Action) or not action.names <= {"close", "lock"}

    def _trim(self, tokens: tuple[Token, ...]) -> tuple[Token, ...]:
        """Remove courtesies from both ends."""
        while tokens and (size := phrase_at(tokens, 0, self._pack.courtesy)):
            tokens = tokens[size:]
        trimmed = True
        while tokens and trimmed:
            trimmed = False
            for size in range(min(4, len(tokens)), 0, -1):
                if tuple(t.fold for t in tokens[-size:]) in self._pack.courtesy:
                    tokens, trimmed = tokens[:-size], True
                    break
        return tokens

    def _same_verbs(self, heard: tuple[Token, ...], wanted: tuple[Token, ...]) -> bool:
        """A verb that was heard well must stay; one that was not may not change who acts."""
        said = {word.fold for word in wanted}
        if any(self._verbs.is_verb(word) and word.fold not in said for word in heard):
            return False
        pack = self._pack
        if pack.particles:
            ours = {w.fold for w in heard} & (pack.particles | pack.doubtful_particles)
            theirs = {w.fold for w in wanted} & (pack.particles | pack.doubtful_particles)
            if (ours or theirs) and any(self._verbs.is_verb(w) for w in wanted) and ours != theirs:
                return False
        if len(heard) != len(wanted):
            return True
        return all(self._same_ending(a, b) for a, b in zip(heard, wanted, strict=True))

    def _same_ending(self, heard: Token, wanted: Token) -> bool:
        if heard.fold == wanted.fold:
            # "limpió" is not "limpio", but "frió" can only be a badly written "frío".
            return heard.text == wanted.text or not (
                heard.text.endswith(self._pack.past_endings) and wanted.text == wanted.fold
            )
        if not self._pack.final_vowel_matters or len(heard.fold) < 4:
            return True
        if heard.text.endswith(self._pack.past_endings):
            return False
        one, other = heard.fold[-1], wanted.fold[-1]
        return one == other or one not in "aeo" or other not in "aeo"

    def _literal(self, heard: tuple[Token, ...], wanted: tuple[Token, ...]) -> float:
        if not self._same_verbs(heard, wanted):
            return 0.0
        sounds = self._pack.sounds
        return min(
            compare(make_key((a,), sounds), make_key((b,), sounds), sounds)
            for a, b in zip(heard, wanted, strict=True)
        )

    def _slot(self, name: str, words: tuple[Token, ...]) -> tuple[str | None, float]:
        """Return the corrected contents of an open part, or None if it is not recognized."""
        table: NameTable[Name] | None = self._index.lists.get(name)
        kinds: frozenset[str] = frozenset({"value"})
        minimum = self._limits.name
        if table is None:
            kind = self._pack.slot_kinds.get(fold(name))
            if kind is None:
                return None, 0.0
            kinds = frozenset({"entity"} if kind == "name" else {kind})
            table = self._index.names if kind == "name" else self._index.places
            minimum = self._limits.name if kind == "name" else self._limits.area
        groups: list[list[Token]] = [[]]
        joiners: list[str] = []
        for word in words:
            if word.fold in self._pack.conjunctions and groups[-1]:
                joiners.append(word.text)
                groups.append([])
            else:
                groups[-1].append(word)
        written, worst = [], 1.0
        for group in groups:
            articles = []
            while group and group[0].fold in self._pack.skip_words:
                articles.append(group.pop(0).text)
            if not group:
                return None, 0.0
            found = [
                (entry, score)
                for entry, score in table.find(*self._index.keys(tuple(group)), minimum - MARGIN)
                if entry.kind in kinds
                and (score == 1 or not self._index.is_other_word(group, entry.full))
            ]
            if not found or found[0][1] < minimum:
                return None, 0.0
            if any(e.output != found[0][0].output and found[0][1] - s < MARGIN for e, s in found):
                return None, 0.0
            entry, score = found[0]
            same = fold(entry.output) == fold(" ".join(word.text for word in group))
            text = " ".join(word.text for word in group) if same else entry.output
            written.append(" ".join([*articles, text]))
            worst = min(worst, score)
        result = written[0]
        for joiner, text in zip(joiners, written[1:], strict=True):
            result += f" {joiner} {text}"
        return result, worst


def _sentence_check(sentence: Sentence | OpenSentence) -> Check:
    if sentence.kind == "trigger":
        return Check(CheckKind.TRIGGER, template=sentence.template)
    return Check(CheckKind.ANY, template=sentence.template)

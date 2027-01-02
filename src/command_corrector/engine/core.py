"""Deciding what was said: a single clear answer, or none."""

import re
from collections.abc import Callable

from ..catalog.index import HomeIndex
from ..user_config.models import EMPTY, UserConfig
from .candidate import Candidate
from .commands import EXTRA_WORD_PENALTY, CommandReader
from .decision import Check, CheckKind, Decision, Outcome, PartMatch, unchanged
from .guards import Guard, find_guards
from .sentences import SentenceReader
from .text import Token, fold
from .verbs import Action, Doubt, VerbFinder, phrase_at
from .vocabulary import MARGIN, Vocabulary

type Note = Callable[[str], None]


def _nobody(_: str) -> None:
    """Nobody wants to know the steps."""


class Engine:
    """Corrects sentences for one language and one picture of the home."""

    def __init__(
        self, index: HomeIndex, config: UserConfig = EMPTY, *, allow_sensitive: bool = False
    ) -> None:
        self._index = index
        self._pack = index.pack
        self._limits = config.thresholds
        self._allow_sensitive = allow_sensitive
        self._verbs = VerbFinder(index.pack)
        self._words = Vocabulary(index, self._verbs)
        self._sentences = SentenceReader(index, self._verbs, config.thresholds)
        self._commands = CommandReader(
            index, self._words, config.thresholds, allow_sensitive=allow_sensitive
        )
        self._never = frozenset(self._pack.phrase(word) for word in config.never_correct)
        self._never_patterns = tuple(re.compile(p, re.IGNORECASE) for p in config.never_patterns)
        self._replacements = sorted(
            (
                (tuple(t.text for t in self._pack.tokenize(wrong)), right)
                for wrong, right in config.replacements.items()
            ),
            key=lambda item: -len(item[0]),
        )

    def correct(self, text: str, note: Note = _nobody) -> Decision:
        """Return the correction of a sentence, or the same sentence and the reason.

        `note` receives each step, for whoever wants to follow them.
        """
        replaced = self._replace(text)
        if replaced != text:
            note(f"your replacements turn it into {replaced!r}")
        tokens = self._pack.tokenize(replaced)
        if not tokens:
            return unchanged(text, Outcome.NO_CANDIDATE, "there are no words")
        if self._is_never(replaced, tokens):
            return unchanged(text, Outcome.BLOCKED, "a word from never_correct")
        guards = find_guards(text, self._pack.tokenize(text), self._pack)
        guards += find_guards(replaced, tokens, self._pack) if replaced != text else ()

        if guards:
            signs = ", ".join(repr(" ".join(guard.words)) for guard in guards)
            note(f"it may not be an order, because of {signs}")

        action = self._verbs.find(tokens)
        candidates = [*self._sentences.complete(tokens), *self._sentences.with_open_parts(tokens)]
        problem = ""
        if isinstance(action, Doubt):
            problem = action.reason
            note(f"action: {problem}")
            candidates = [c for c in candidates if c.score >= 0.97]
        elif action is not None:
            note(f"action: {action.heard!r} -> {action.form.text!r} ({action.score:.0%})")
            penalty, problem = self._before(action, note)
            if problem:
                candidates = [c for c in candidates if self._keeps_verb(c, action)]
            else:
                candidates += self._commands.read(action, penalty)
        else:
            note("action: none was found")
        allowed = [c for c in candidates if all(g.excused_by(c.words) for g in guards)]
        if guards and not allowed:
            return unchanged(text, Outcome.BLOCKED, _guard_reason(guards))
        # What only resembles a sentence must not hide an order that can be repaired.
        weak = all(c.score < self._minimum(c) and not c.sensitive for c in allowed)
        if allowed and not weak:
            return self._choose(text, allowed, note)
        if not allowed:
            note("no device, area or sentence of the home fits")
        if isinstance(action, Action) and not problem and not guards:
            fixed = self._commands.repair_for_room(replaced, tokens, action)
            if fixed is not None:
                return self._choose(text, [fixed], note)
        if allowed:
            return self._choose(text, allowed, note)
        if replaced != text and not problem:
            if self._sentences.is_sensitive(replaced) and not self._allow_sensitive:
                return unchanged(text, Outcome.SENSITIVE, "it could open or unlock something")
            # The user's own replacement may be all that was needed; it still has to be confirmed.
            part = PartMatch("replacement", text, replaced, 1.0)
            return Decision(
                text,
                replaced,
                Outcome.CORRECTED,
                1.0,
                (part,),
                "replacement",
                Check(CheckKind.ANY),
            )
        if problem:
            return unchanged(text, Outcome.BLOCKED, problem)
        return unchanged(text, Outcome.NO_CANDIDATE, "nothing in the home is close enough")

    def correct_open_parts(self, text: str, template: str, note: Note = _nobody) -> Decision:
        """Fix the open parts of an automation sentence Home Assistant already accepts.

        Home Assistant takes anything there, so "clean the kitchin" looks understood although
        the automation receives an area that does not exist.
        """
        tokens = self._pack.tokenize(text)
        if self._is_never(text, tokens):
            return unchanged(text, Outcome.BLOCKED, "a word from never_correct")
        found = [
            candidate
            for sentence in self._index.open_sentences
            if sentence.template == template
            for candidate in self._sentences.fit(sentence, tokens, text)
        ]
        found = [c for c in found if c.text.casefold() != text.casefold()]
        if not found:
            return unchanged(text, Outcome.UNDERSTOOD, "Home Assistant understands it")
        return self._choose(text, found, note)

    def _choose(self, text: str, candidates: list[Candidate], note: Note) -> Decision:
        candidates.sort(key=lambda c: (-c.rank, -c.score, len(c.text), c.text))
        shown = list({c.text: f"{c.text!r} ({c.score:.0%})" for c in reversed(candidates)}.items())
        note("candidates: " + ", ".join(words for _, words in shown[:-4:-1]))
        best = candidates[0]
        rivals = [
            c for c in candidates[1:] if c.destination != best.destination and c.text != best.text
        ]
        close = [
            c for c in rivals if best.rank - c.rank < MARGIN and not best.is_more_precise_than(c)
        ]
        decision = Decision(
            text,
            best.text,
            Outcome.CORRECTED,
            round(best.score, 3),
            best.parts,
            "approximate match" if best.score < 1 else "same words in a form that is understood",
            best.check,
            only_candidate=not rivals,
        )
        if best.sensitive and not self._allow_sensitive:
            return decision.rejected(Outcome.SENSITIVE, "it would open or unlock something")
        if any(c.sensitive for c in close) and not self._allow_sensitive:
            return decision.rejected(Outcome.SENSITIVE, "it could open or unlock something")
        if best.score < self._minimum(best):
            return decision.rejected(Outcome.NO_CANDIDATE, "not similar enough")
        if close:
            return decision.rejected(Outcome.AMBIGUOUS, "two candidates are too similar")
        if best.text.casefold() == text.casefold():
            return unchanged(text, Outcome.NO_CANDIDATE, "there is nothing to correct")
        return decision

    def _minimum(self, candidate: Candidate) -> float:
        kinds = {part.kind for part in candidate.parts}
        if kinds & {"sentence", "literal"}:
            return self._limits.sentence
        limits = {"name": self._limits.name, "area": self._limits.area}
        penalty = sum(EXTRA_WORD_PENALTY for part in candidate.parts if part.kind == "extra")
        return min((limits[k] for k in kinds if k in limits), default=0.8) - penalty

    def _replace(self, text: str) -> str:
        if not self._replacements:
            return text
        tokens = self._pack.tokenize(text)
        result, position, place = "", 0, 0
        while place < len(tokens):
            for wrong, right in self._replacements:
                if wrong and tuple(t.text for t in tokens[place : place + len(wrong)]) == wrong:
                    result += text[position : tokens[place].start] + right
                    place += len(wrong)
                    position = tokens[place - 1].end
                    break
            else:
                place += 1
        return result + text[position:]

    def _is_never(self, text: str, tokens: tuple[Token, ...]) -> bool:
        return any(phrase_at(tokens, n, self._never) for n in range(len(tokens))) or any(
            pattern.search(text) for pattern in self._never_patterns
        )

    def _before(self, action: Action, note: Note) -> tuple[int, str]:
        """Check the words before the verb. Returns how many are unknown, and the problem."""
        pack, words = self._pack, action.before
        place = extra = 0
        requested = False
        while place < len(words):
            if size := phrase_at(words, place, pack.request_prefixes):
                requested = True
            elif size := phrase_at(words, place, pack.courtesy):
                pass
            else:
                word = words[place]
                if word.fold in pack.subjects or word.number is not None:
                    note(f"before the action there is {word.text!r}, as when someone else does it")
                    return 0, "someone else does it"
                if self._words.is_meaningful(word):
                    note(f"before the action there is {word.text!r}, which means something else")
                    return 0, "there is something before the action"
                note(f"before the action there is {word.text!r}, which is not known")
                extra, size = extra + 1, 1
            place += size
        if extra > 1:
            return 0, "too many words before the action"
        if action.needs_request and not requested:
            polite = any(
                phrase_at(action.rest, n, pack.please) for n in range(len(action.rest))
            ) or any(phrase_at(words, n, pack.please) for n in range(len(words)))
            if not polite:
                return 0, "the verb is not in the form of an order"
        return extra, ""

    def _keeps_verb(self, candidate: Candidate, action: Action) -> bool:
        """A complete sentence may contain a verb that alone would not be an order."""
        return all(fold(word) in candidate.words for word in action.heard.split())


def _guard_reason(guards: tuple[Guard, ...]) -> str:
    return "it is not an order: negation, past, condition, reminder or question"

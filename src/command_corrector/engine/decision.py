"""The answer of the engine. Logs, metrics and tests all read from here."""

from dataclasses import dataclass, field, replace
from enum import StrEnum


class Outcome(StrEnum):
    CORRECTED = "corrected"
    UNDERSTOOD = "already_understood"
    BLOCKED = "blocked"
    AMBIGUOUS = "ambiguous"
    SENSITIVE = "sensitive"
    NO_CANDIDATE = "no_candidate"
    UNCONFIRMED = "unconfirmed"
    TIMEOUT = "timeout"
    UNSUPPORTED = "unsupported_language"
    ERROR = "error"
    OFF = "off"


@dataclass(frozen=True, slots=True)
class PartMatch:
    """One part of the sentence: what was heard, what it was taken for and how sure we are."""

    kind: str
    heard: str
    matched: str
    score: float


class CheckKind(StrEnum):
    """What the confirmation of a corrected sentence has to prove."""

    COMMAND = "command"  # one of the intents, aimed at one of the targets
    TRIGGER = "trigger"  # exactly this automation sentence
    ANY = "any"  # understood in any way
    ROOM = "room"  # valid once the speaker's room is known


@dataclass(frozen=True, slots=True)
class Check:
    kind: CheckKind
    intents: frozenset[str] = frozenset()
    targets: frozenset[str] = frozenset()
    template: str = ""


@dataclass(frozen=True, slots=True)
class Decision:
    original: str
    result: str
    outcome: Outcome
    score: float | None = None
    parts: tuple[PartMatch, ...] = ()
    reason: str = ""
    check: Check | None = field(default=None, repr=False)
    only_candidate: bool = True  # nothing else came close
    confirmed_by: str = ""

    @property
    def changed(self) -> bool:
        return self.result != self.original

    def rejected(self, outcome: Outcome, reason: str) -> Decision:
        """Keep the explanation of what was tried, but let the original text through."""
        return replace(self, result=self.original, outcome=outcome, reason=reason)


def unchanged(text: str, outcome: Outcome, reason: str) -> Decision:
    return Decision(text, text, outcome, reason=reason)

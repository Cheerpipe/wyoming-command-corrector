"""A possible reading of a sentence."""

from dataclasses import dataclass

from .decision import Check, PartMatch


@dataclass(frozen=True, slots=True)
class Candidate:
    text: str
    score: float  # the weakest part
    rank: float  # without the action, which is common to all of them
    parts: tuple[PartMatch, ...]
    check: Check
    words: frozenset[str]  # folded words of the names or sentences that were matched
    sensitive: bool = False

    span: tuple[int, int] = (0, 0)  # words taken by the name

    @property
    def destination(self) -> object:
        return self.check

    def is_more_precise_than(self, other: Candidate) -> bool:
        """Tell whether both read the same words and this one explains more of them.

        "luz del pasillo" is the name of a light before it is the lights of the hallway.
        """
        if self.rank < other.rank or other.span == (0, 0):
            return False
        (start, end), (first, last) = self.span, other.span
        return start <= first and last <= end and end - start > last - first

"""The contents of a user file, already validated."""

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Thresholds:
    """How similar something must be to be corrected, from 0 to 1."""

    name: float = 0.80
    area: float = 0.80
    sentence: float = 0.85


@dataclass(frozen=True, slots=True)
class UserSentence:
    """A complete sentence, and what to write when it is heard (itself, by default)."""

    template: str
    output: str | None = None


@dataclass(frozen=True, slots=True)
class UserConfig:
    """Everything a user file may add. An empty one is the normal case."""

    replacements: Mapping[str, str] = field(default_factory=dict)
    aliases: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    actions: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    types: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    sentences: tuple[UserSentence, ...] = ()
    lists: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    rules: Mapping[str, str] = field(default_factory=dict)
    never_correct: tuple[str, ...] = ()
    never_patterns: tuple[str, ...] = ()
    thresholds: Thresholds = Thresholds()


EMPTY = UserConfig()

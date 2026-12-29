"""What Home Assistant, or its grammar run locally, makes of a sentence."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Source(StrEnum):
    """Which kind of sentence matched."""

    TRIGGER = "trigger"
    CUSTOM = "custom"
    BUILTIN = "builtin"


@dataclass(frozen=True, slots=True)
class Understanding:
    """A sentence that was understood completely."""

    source: Source
    template: str = ""
    intent: str | None = None
    slots: Mapping[str, Any] = field(default_factory=dict)
    targets: frozenset[str] = frozenset()
    accepts_anything: bool = False  # it has an open part, such as the title of a song

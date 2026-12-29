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


MOST_TARGETS = 5  # in a message; a whole floor of lights would not let you read the rest


def what_it_does(understood: Understanding | None) -> str:
    """Tell it to a person."""
    if understood is None:
        return "does not understand it"
    if understood.source is Source.TRIGGER:
        return f"it is the sentence of an automation ({understood.template})"
    name = understood.intent or "a sentence of yours"
    if not understood.targets:
        return name
    targets = sorted(understood.targets)
    more = len(targets) - MOST_TARGETS
    shown = ", ".join(targets[:MOST_TARGETS])
    return f"{name}, for {shown}" + (f" and {more} more" if more > 0 else "")

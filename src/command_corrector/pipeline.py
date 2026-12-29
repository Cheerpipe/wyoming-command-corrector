"""What a corrected sentence has to prove before it goes out. No network here."""

from .catalog.models import Home
from .engine.commands import SENSITIVE_CLASSES
from .engine.decision import Check, CheckKind
from .understanding import Source, Understanding


def confirms(check: Check, understood: Understanding | None) -> bool:
    """Tell whether an understanding is the one the engine wanted to reach."""
    if understood is None:
        return False
    match check.kind:
        case CheckKind.TRIGGER:
            return understood.source is Source.TRIGGER and understood.template == check.template
        case CheckKind.COMMAND:
            return understood.intent in check.intents and bool(check.targets & understood.targets)
        case CheckKind.ROOM:
            return understood.intent in check.intents
        case CheckKind.ANY:
            return True


def opens_something(home: Home, understood: Understanding) -> bool:
    """Tell whether a sentence would unlock a lock or open a door, a gate or a garage.

    The engine already avoids it. This looks at what Home Assistant says it would do, so it also
    covers sentences that the engine did not build word by word.
    """
    return any(
        (entity.domain == "lock" and understood.intent in {"HassTurnOff", "HassUnlock"})
        or (
            entity.domain == "cover"
            and entity.device_class in SENSITIVE_CLASSES
            and understood.intent in {"HassTurnOn", "HassOpenCover", "HassSetPosition"}
        )
        for entity in home.entities
        if entity.entity_id in understood.targets
    )

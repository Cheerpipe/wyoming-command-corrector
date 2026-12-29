"""The official Home Assistant grammar, run locally over a snapshot of the home.

It follows the order of Home Assistant's own agent: sentence triggers first, then custom and
built-in sentences. It serves two purposes: a stricter confirmation when Home Assistant cannot
be asked, and the judge of the accuracy tests, which run without a network.
"""

import logging
from collections.abc import Iterable, Mapping
from functools import lru_cache
from typing import Any

from hassil.errors import MissingListError, MissingRuleError
from hassil.expression import Expression, Group, ListReference
from hassil.intents import Intents, SlotList, TextSlotList, WildcardSlotList
from hassil.recognize import (
    RecognizeResult,
    recognize_all,
    recognize_ranked,
)
from hassil.util import merge_dict, remove_punctuation
from home_assistant_intents import get_intents

from .catalog.models import Entity, Home
from .understanding import Source, Understanding

_CUSTOM = "custom_sentence"
_LOGGER = logging.getLogger(__name__)


@lru_cache(maxsize=8)
def official_data(language: str) -> dict[str, Any]:
    """Return the official data of a language. Callers must not modify it."""
    data = get_intents(language)
    if data is None:
        raise ValueError(f"home-assistant-intents has no data for {language!r}")
    return data


@lru_cache(maxsize=8)
def _official_intents(language: str) -> Intents:
    return Intents.from_dict(official_data(language))


def wildcard_names(expression: Expression) -> set[str]:
    """Return the names between braces used by an expression."""
    if isinstance(expression, ListReference):
        return {expression.slot_name}
    names: set[str] = set()
    if isinstance(expression, Group):
        for item in expression.items:
            names |= wildcard_names(item)
    return names


def trigger_intents(language: str, sentences: Iterable[str]) -> Intents:
    """Build the trigger grammar like Home Assistant does: every list accepts anything."""
    intents = Intents.from_dict(
        {
            "language": language,
            "intents": {
                str(number): {"data": [{"sentences": [sentence]}]}
                for number, sentence in enumerate(sentences)
            },
        }
    )
    for intent in intents.intents.values():
        for data in intent.data:
            for sentence in data.sentences:
                for name in wildcard_names(sentence.expression):
                    intents.slot_lists[name] = WildcardSlotList(name)
    return intents


class LocalGrammar:
    """Recognizes sentences for one language and one home."""

    def __init__(self, language: str, home: Home, custom: Iterable[Mapping[str, Any]] = ()) -> None:
        self._language = language
        self._home = home
        custom = list(custom)
        if custom:
            merged: dict[str, Any] = {}
            merge_dict(merged, official_data(language))
            for document in custom:
                merge_dict(merged, _mark_custom(document))
            self._intents = Intents.from_dict(merged)
        else:
            self._intents = _official_intents(language)
        self._triggers = trigger_intents(home.language, home.triggers) if home.triggers else None
        self._slot_lists = _slot_lists(home)

    def understand(self, text: str, *, in_a_room: bool = False) -> Understanding | None:
        """Return what the sentence means, or None when it is not understood completely.

        `in_a_room` says that the speaker's room is known, as with a voice satellite.
        """
        if self._triggers is not None:
            for result in recognize_all(text, self._triggers):
                return Understanding(
                    Source.TRIGGER,
                    _template(result),
                    slots={k: str(v.value).strip() for k, v in result.entities.items()},
                )
        context = None
        if in_a_room:
            # A name nobody can say: it only tells hassil that there is a room.
            context = {"area": {"value": "\0", "text": "\0"}}
        results = self._recognize(text, context)
        if not results:
            return None
        best = results[0]
        custom = bool(best.intent_metadata and best.intent_metadata.get(_CUSTOM))
        return Understanding(
            Source.CUSTOM if custom else Source.BUILTIN,
            _template(best),
            best.intent.name,
            {k: v.value for k, v in best.entities.items() if v.value != "\0"},
            self._targets(best),
            any(entity.is_wildcard for entity in best.entities.values()),
        )

    def _recognize(self, text: str, context: dict[str, Any] | None) -> list[RecognizeResult]:
        def with_grammar(intents: Intents) -> list[RecognizeResult]:
            return recognize_ranked(
                text,
                intents,
                slot_lists=self._slot_lists,
                intent_context=context,
                language=self._language,
                best_metadata_key=_CUSTOM,
                best_slot_name="name",
            )

        try:
            return with_grammar(self._intents)
        except (MissingListError, MissingRuleError) as error:
            official = _official_intents(self._language)
            if self._intents is official:
                raise
            # A custom sentence uses a list or a rule that does not exist.
            _LOGGER.warning("The custom sentences are not used, one is not valid: %s", error)
            self._intents = official
            return with_grammar(official)

    def _targets(self, result: RecognizeResult) -> frozenset[str]:
        slots = {k: v.value for k, v in result.entities.items() if v.value != "\0"}
        if not slots.keys() & {"name", "area", "floor", "domain", "device_class"}:
            return frozenset()

        def wanted(entity: Entity) -> bool:
            area = self._home.areas_by_id.get(entity.area_id or "")
            floor = next(
                (f for f in self._home.floors if area and f.floor_id == area.floor_id), None
            )
            return (
                ("name" not in slots or _named(slots["name"], entity.names))
                and (
                    "area" not in slots or (area is not None and _named(slots["area"], area.names))
                )
                and (
                    "floor" not in slots
                    or (floor is not None and _named(slots["floor"], floor.names))
                )
                and ("domain" not in slots or entity.domain in _as_set(slots["domain"]))
                and (
                    "device_class" not in slots
                    or entity.device_class in _as_set(slots["device_class"])
                )
            )

        return frozenset(e.entity_id for e in self._home.entities if wanted(e))


def _template(result: RecognizeResult) -> str:
    return (result.intent_sentence.text or "") if result.intent_sentence else ""


def _as_set(value: Any) -> set[str]:
    return set(value) if isinstance(value, (list, tuple, set)) else {str(value)}


def _named(value: Any, names: Iterable[str]) -> bool:
    wanted = str(value).strip().casefold()
    return any(name.strip().casefold() == wanted for name in names)


def _mark_custom(document: Mapping[str, Any]) -> dict[str, Any]:
    marked: dict[str, Any] = dict(document)
    marked["intents"] = {
        name: {
            **intent,
            "data": [
                {**data, "metadata": {**data.get("metadata", {}), _CUSTOM: True}}
                for data in intent.get("data", [])
            ],
        }
        for name, intent in document.get("intents", {}).items()
    }
    return marked


def _slot_lists(home: Home) -> dict[str, SlotList]:
    def text_list(name: str, rows: Iterable[tuple[str, dict[str, Any]]]) -> SlotList:
        cleaned = ((remove_punctuation(text).strip(), text, context) for text, context in rows)
        return TextSlotList.from_tuples(
            [row for row in cleaned if row[0]], name=name, allow_template=False
        )

    return {
        "name": text_list(
            "name",
            (
                (
                    name,
                    {"domain": entity.domain}
                    | ({"device_class": entity.device_class} if entity.device_class else {}),
                )
                for entity in home.entities
                for name in entity.names
            ),
        ),
        "area": text_list("area", ((name, {}) for area in home.areas for name in area.names)),
        "floor": text_list("floor", ((name, {}) for floor in home.floors for name in floor.names)),
    }

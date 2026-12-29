"""Commands: an action, a name or an area, and sometimes a value."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from ..catalog.index import HomeIndex, Name, NameTable, is_sensitive_text
from ..catalog.models import Entity
from ..user_config.models import Thresholds
from .candidate import Candidate
from .decision import Check, CheckKind, PartMatch
from .similarity import compare, make_key
from .text import Token, fold
from .verbs import SPLIT, Action, phrase_at
from .vocabulary import MARGIN, Vocabulary

EXTRA_WORD_PENALTY = 0.04
MAX_EXTRA_WORDS = 2
SHORT_NAME = 4  # letters; below this, one wrong letter is too much
SHORT_NAME_SCORE = 0.88
SWITCHABLE = frozenset({"light", "switch", "fan", "media_player", "input_boolean", "climate"})
# Which entities an action can use, and the sentence that is written for each one.
USES: Mapping[str, Mapping[str, str]] = {
    "turn_on": dict.fromkeys(SWITCHABLE, "turn_on") | {"scene": "activate", "script": "run"},
    "turn_off": dict.fromkeys(SWITCHABLE, "turn_off"),
    "activate": {"scene": "activate", "script": "run"},
    "run": {"script": "run"},
    "open": {"cover": "open", "lock": "unlock"},
    "close": {"cover": "close"},
    "unlock": {"lock": "unlock"},
    "pause": {"media_player": "pause"},
    "return": {"vacuum": "return"},
    "set": {"light": "set", "media_player": "set"},
}
INTENTS = {
    "turn_on": "HassTurnOn",
    "turn_off": "HassTurnOff",
    "activate": "HassTurnOn",
    "run": "HassTurnOn",
    "open": "HassTurnOn",
    "close": "HassTurnOff",
    "unlock": "HassTurnOff",
    "pause": "HassMediaPause",
    "return": "HassVacuumReturnToBase",
    "brightness": "HassLightSet",
    "color": "HassLightSet",
    "volume": "HassSetVolume",
}
SENSITIVE_CLASSES = frozenset({"garage", "gate", "door", "window"})


@dataclass(frozen=True, slots=True)
class Span:
    """A stretch of the sentence that resembles a name."""

    start: int
    end: int
    name: Name
    score: float
    heard: str


@dataclass(frozen=True, slots=True)
class Value:
    """A percentage or a color, and the words it takes."""

    kind: str
    text: str
    places: frozenset[int]


@dataclass(slots=True)
class Outside:
    """What the words that are not part of the name turned out to be."""

    extra: int = 0
    types: list[tuple[str, str | None, float, str]] = field(default_factory=list)
    aspects: set[str] = field(default_factory=set)
    place: Span | None = None


class CommandReader:
    """Builds every command that the words after the action could mean."""

    def __init__(
        self, index: HomeIndex, vocabulary: Vocabulary, limits: Thresholds, *, allow_sensitive: bool
    ) -> None:
        self._index = index
        self._pack = index.pack
        self._words = vocabulary
        self._limits = limits
        self._allow_sensitive = allow_sensitive

    def read(self, action: Action, extra_before: int) -> Iterable[Candidate]:
        rest = action.rest
        if not rest or len(rest) > 16:
            return
        free = self._words.free_words(rest)
        value = self._value(rest)
        name_spans = self._spans(rest, self._index.names, self._limits.name)
        place_spans = self._spans(rest, self._index.places, self._limits.area)
        for name in sorted(action.names):
            uses = USES.get(name)
            if uses is None:
                continue
            for span in name_spans:
                yield from self._on_name(
                    action, name, uses, span, place_spans, rest, free, value, extra_before
                )
            if name in {"turn_on", "turn_off", "open", "close", "set"}:
                for span in place_spans:
                    yield from self._on_place(action, name, span, rest, free, value, extra_before)

    def _spans(
        self, rest: tuple[Token, ...], table: NameTable[Name], threshold: float
    ) -> list[Span]:
        spans = []
        content = [n for n, w in enumerate(rest) if w.fold not in self._pack.skip_words]
        for first, start in enumerate(content):
            for last in content[first : first + 9]:
                words = rest[start : last + 1]
                key, full = self._index.keys(words)
                heard = " ".join(word.text for word in words)
                for name, score in table.find(key, full, threshold - MARGIN):
                    if len(name.key.fold) <= SHORT_NAME and score < SHORT_NAME_SCORE:
                        continue
                    if score < 1 and self._index.is_other_word(words, name.full):
                        continue
                    spans.append(Span(start, last + 1, name, score, heard))
        # The best readings are enough: the rest could never be chosen nor be a close rival.
        spans.sort(key=lambda span: (-span.score, span.start - span.end))
        return spans[:24]

    def _value(self, rest: tuple[Token, ...]) -> tuple[list[Value], frozenset[int]]:
        """Return the possible values, and the places taken by signs such as "%"."""
        values: list[Value] = []
        signs: set[int] = set()
        for place, word in enumerate(rest):
            size = phrase_at(rest, place, self._pack.percent) or int(word.is_percent)
            if size and place and rest[place - 1].number is not None:
                signs.update(range(place, place + size))
        for place, word in enumerate(rest):
            if place in signs:
                continue
            if word.number is not None and 0 <= word.number <= 100:
                values.append(Value("number", str(word.number), frozenset({place})))
            elif color := self._words.color_of(word):
                values.append(Value("color", color, frozenset({place})))
        return values, frozenset(signs)

    def _outside(
        self,
        rest: tuple[Token, ...],
        used: frozenset[int],
        free: frozenset[int],
        places: Iterable[Span] = (),
    ) -> Outside | None:
        """Explain every word that is not part of the name, or give up."""
        found = Outside()
        for span in places:
            words = frozenset(range(span.start, span.end))
            if words & used or span.score < self._limits.area:
                continue
            if found.place is None or (span.score, span.end - span.start) > (
                found.place.score,
                found.place.end - found.place.start,
            ):
                found.place = span
        if found.place is not None:
            used |= frozenset(range(found.place.start, found.place.end))
        for place, word in enumerate(rest):
            if place in used or place in free:
                continue
            if kind := self._words.type_of(word):
                found.types.append(kind)
            elif aspect := self._words.aspect_of(word):
                found.aspects.add(aspect)
            elif self._words.is_meaningful(word) or self._words.is_of_a_sentence(word):
                return None
            else:
                found.extra += 1
        return found if found.extra <= MAX_EXTRA_WORDS else None

    def _on_name(
        self,
        action: Action,
        name: str,
        uses: Mapping[str, str],
        span: Span,
        places: list[Span],
        rest: tuple[Token, ...],
        free: frozenset[int],
        value: tuple[list[Value], frozenset[int]],
        extra_before: int,
    ) -> Iterable[Candidate]:
        entities = [e for e in span.name.entities if e.domain in uses]
        if not entities:
            return
        used = frozenset(range(span.start, span.end))
        template, written = uses[entities[0].domain], ""
        if name == "return":
            free |= self._base_words(rest)
        numbers, signs = value
        chosen = [v for v in numbers if not v.places & used]
        if name == "set" or (name == "turn_on" and chosen):
            if len(chosen) != 1:
                return
            used |= chosen[0].places | signs
            written = chosen[0].text
        outside = self._outside(rest, used, free, places)
        if outside is None or outside.extra + extra_before > MAX_EXTRA_WORDS:
            return
        if written:
            chosen_template = _value_template(chosen[0].kind, entities, outside.aspects)
            if chosen_template is None:
                return
            template, wanted = chosen_template
            entities = [e for e in entities if e.domain == wanted]
        elif outside.aspects:
            return
        for domain, device_class, _, _ in outside.types:
            entities = [
                e for e in entities if e.domain == domain and device_class in {None, e.device_class}
            ]
        if outside.place is not None:
            place = outside.place.name
            entities = [e for e in entities if self._index.in_place(e, place)]
        entities = [e for e in entities if uses.get(e.domain) == uses[entities[0].domain]]
        if not entities:
            return
        area = ""
        if outside.place is not None and f"{template}_area" in self._pack.templates and not written:
            template, area = f"{template}_area", outside.place.name.output
        text = self._pack.templates[template].format(
            name=span.name.output, area=area, value=written
        )
        yield self._candidate(
            action,
            text,
            [
                PartMatch("name", span.heard, span.name.output, round(span.score, 3)),
                *_place_parts(outside),
            ],
            outside,
            extra_before,
            INTENTS[template.removesuffix("_area")],
            frozenset(e.entity_id for e in entities),
            any(self._is_sensitive(name, e, span.name.output) for e in entities),
            (span.start, span.end),
        )

    def _on_place(
        self,
        action: Action,
        name: str,
        span: Span,
        rest: tuple[Token, ...],
        free: frozenset[int],
        value: tuple[list[Value], frozenset[int]],
        extra_before: int,
    ) -> Iterable[Candidate]:
        """Lights or covers of an area: "turn off the lights in the kitchen"."""
        if span.score < self._limits.area:
            return
        used = frozenset(range(span.start, span.end))
        numbers, signs = value
        chosen = [v for v in numbers if not v.places & used]
        if name == "set":
            if len(chosen) != 1:
                return
            used |= chosen[0].places | signs
        # "All the lights in the kitchen" are the lights in the kitchen. "Everything in the kitchen"
        # is more than its lights, so without a type the word is still in the way.
        every = {n for n, word in enumerate(rest) if word.fold in self._pack.quantifiers} - used
        outside = self._outside(rest, used, free | every)
        if outside is None or outside.extra + extra_before > MAX_EXTRA_WORDS:
            return
        if every and not outside.types:
            return
        inside = [e for e in self._index.home.entities if self._index.in_place(e, span.name)]
        domains = {domain for domain, _, _, _ in outside.types}
        classes = {kind for _, kind, _, _ in outside.types}
        word = written = ""
        if name in {"open", "close"}:
            if domains != {"cover"} or len(classes) != 1 or span.name.kind != "area":
                return
            entities = [e for e in inside if e.domain == "cover" and e.device_class in classes]
            template, intent = f"covers_{name}", INTENTS[name]
            word = self._pack.cover_plurals.get(next(iter(classes)) or "", outside.types[0][3])
        else:
            if domains - {"light"}:
                return
            if not domains and (not self._pack.bare_area_is_lights or outside.extra):
                return  # in "activa la entrada nintendo" they are not the lights of the entrance
            entities = [e for e in inside if e.domain == "light"]
            if name == "set":
                chosen_template = _value_template(chosen[0].kind, entities, outside.aspects)
                if chosen_template is None or chosen_template[0] == "volume":
                    return
                template, written = f"{chosen_template[0]}_area", chosen[0].text
                intent = INTENTS[chosen_template[0]]
            else:
                if outside.aspects:
                    return
                template = "lights_on" if name == "turn_on" else "lights_off"
                intent = INTENTS[name]
            if span.name.kind == "floor":
                template += "_floor"
        if not entities or template not in self._pack.templates:
            return
        text = self._pack.templates[template].format(
            area=span.name.output, type=word, value=written
        )
        yield self._candidate(
            action,
            text,
            [PartMatch("area", span.heard, span.name.output, round(span.score, 3))],
            outside,
            extra_before,
            intent,
            frozenset(e.entity_id for e in entities),
            any(self._is_sensitive(name, e, "") for e in entities),
            (span.start, span.end),
        )

    def _candidate(
        self,
        action: Action,
        text: str,
        parts: list[PartMatch],
        outside: Outside,
        extra_before: int,
        intent: str,
        targets: frozenset[str],
        sensitive: bool,
        span: tuple[int, int],
    ) -> Candidate:
        parts += [
            PartMatch("type", word, word, round(score, 3)) for _, _, score, word in outside.types
        ]
        extra = outside.extra + extra_before
        # The score is that of the weakest part, so a perfect name cannot hide a doubtful one.
        rank = min(part.score for part in parts) - EXTRA_WORD_PENALTY * extra
        verb = PartMatch("action", action.heard, action.form.text, action.score)
        parts += [PartMatch("extra", "", "", 1.0)] * extra
        known = frozenset(
            word.fold
            for part in parts
            if part.kind in {"name", "area"}
            for word in self._pack.tokenize(part.matched)
        )
        return Candidate(
            text,
            min(rank, action.score),
            rank,
            (verb, *parts),
            Check(CheckKind.COMMAND, frozenset({intent}), targets),
            known,
            sensitive,
            span,
        )

    def _base_words(self, rest: tuple[Token, ...]) -> frozenset[int]:
        places: set[int] = set()
        for place in range(len(rest)):
            size = phrase_at(rest, place, self._pack.base_words)
            places.update(range(place, place + size))
        return frozenset(places)

    def _is_sensitive(self, action: str, entity: Entity, name: str) -> bool:
        if entity.domain == "lock":
            return True
        if entity.domain == "cover":
            return action != "close" and entity.device_class in SENSITIVE_CLASSES
        if entity.domain in {"switch", "input_boolean", "script", "scene"}:
            # A switch called "Garage door" opens it just the same.
            return is_sensitive_text(name, self._pack) and not any(
                self._words.type_of(word) == ("light", None, 1.0, word.fold)
                for word in self._pack.tokenize(name)
            )
        return False

    def repair_for_room(
        self, text: str, tokens: tuple[Token, ...], action: Action
    ) -> Candidate | None:
        """Fix only the misspelled words of an order that depends on the speaker's room.

        "apaja la luz" becomes "apaga la luz". No destination is ever added.
        """
        pack = self._pack
        if not action.names & {"turn_on", "turn_off", "open", "close", "set", "pause"}:
            return None
        changes: list[tuple[Token, str]] = []
        worst = action.score
        verb = tokens[action.start : action.end + 1]
        spoken = " ".join(word.text for word in verb)
        correct = action.form.text
        if action.form.particle:
            correct = correct.rsplit(" ", 1)[0]
        if fold(spoken) != fold(correct):
            if len(verb) != 1 or action.score == SPLIT:
                return None
            changes.append((verb[0], correct))
        free = self._words.free_words(action.rest)
        found_type = False
        for place, word in enumerate(action.rest):
            if place in free or word.number is not None or word.is_percent:
                continue
            if phrase_at(action.rest, place, pack.percent) or word.fold in pack.room_words:
                continue
            if word.fold in pack.colors:
                continue
            kind = self._words.type_of(word)
            if kind is not None:
                if kind[1] in SENSITIVE_CLASSES and not self._allow_sensitive:
                    return None
                found_type = True
                if kind[3] != word.fold:
                    changes.append((word, self._words.written(kind[3])))
                    worst = min(worst, kind[2])
                continue
            aspect = self._words.aspect_of(word)
            if aspect is None:
                return None
            found_type = True
            if word.fold not in pack.aspects:
                correct = next(
                    known
                    for known, meaning in pack.aspects.items()
                    if meaning == aspect
                    and compare(
                        make_key((word,), pack.sounds),
                        make_key(pack.tokenize(known), pack.sounds),
                        pack.sounds,
                    )
                    >= 0.8
                )
                changes.append((word, correct))
                worst = min(worst, 0.95)
        if not changes or not found_type:
            return None
        result = text
        for word, correct in sorted(changes, key=lambda change: -change[0].start):
            result = result[: word.start] + correct + result[word.end :]
        parts = tuple(PartMatch("word", w.text, c, round(worst, 3)) for w, c in changes)
        intents = {INTENTS[name] for name in action.names if name in INTENTS}
        if "set" in action.names:
            intents |= {"HassLightSet", "HassSetVolume", "HassClimateSetTemperature"}
        return Candidate(
            result, worst, worst, parts, Check(CheckKind.ROOM, frozenset(intents)), frozenset()
        )


def _place_parts(outside: Outside) -> list[PartMatch]:
    if outside.place is None:
        return []
    place = outside.place
    return [PartMatch("area", place.heard, place.name.output, round(place.score, 3))]


def _value_template(kind: str, entities: list[Entity], aspects: set[str]) -> tuple[str, str] | None:
    """Return the sentence for a value and the domain it applies to."""
    domains = {entity.domain for entity in entities}
    if kind == "color":
        return ("color", "light") if "light" in domains and aspects <= {"color"} else None
    if "light" in domains and aspects <= {"brightness"}:
        return "brightness", "light"
    if "media_player" in domains and aspects <= {"volume"}:
        return "volume", "media_player"
    return None

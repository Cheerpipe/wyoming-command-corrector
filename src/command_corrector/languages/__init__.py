"""Language packs: the YAML files of this folder plus the official Home Assistant data."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from functools import lru_cache
from importlib.resources import files
from typing import Any

from hassil.intents import Intents

from ..catalog.templates import expand, list_values
from ..engine.text import Numbers, Sounds, Token, fold, tokenize
from ..grammar import official_data
from ..plain_yaml import load

AVAILABLE = ("es", "en")
_LIMIT = 2000
type Phrase = tuple[str, ...]  # folded words


@dataclass(frozen=True, slots=True)
class VerbForm:
    """A way of saying an action. English ones may end in a particle: turn ... off."""

    action: str
    words: Phrase
    text: str  # with its accents
    needs_request: bool = False
    particle: str | None = None


@dataclass(frozen=True, slots=True)
class TypeWord:
    """A word for a type of thing, such as "light" or "blind"."""

    word: str
    domain: str
    device_class: str | None = None


@dataclass(frozen=True, slots=True)
class LanguagePack:
    """Everything the engine needs to know about a language."""

    code: str
    sounds: Sounds
    numbers: Numbers
    skip_words: frozenset[str]
    templates: Mapping[str, str]
    forms: tuple[VerbForm, ...]
    action_labels: Mapping[str, str]  # what people write in their file -> action
    type_labels: Mapping[str, str]
    opposites: frozenset[frozenset[str]]
    particles: frozenset[str]
    doubtful_particles: frozenset[str]
    not_actions: frozenset[str]
    final_vowel_matters: bool
    past_endings: tuple[str, ...]
    request_prefixes: frozenset[Phrase]
    wishes: frozenset[Phrase]  # the requests that do not ask anyone
    request_endings: tuple[tuple[str, str], ...]
    please: frozenset[Phrase]
    courtesy: frozenset[Phrase]
    subjects: frozenset[str]
    conjunctions: frozenset[str]
    guard_words: frozenset[str]
    guard_sounds: frozenset[str]
    guard_accented: frozenset[str]
    guard_patterns: tuple[re.Pattern[str], ...]
    guard_allowed: frozenset[str]
    types: tuple[TypeWord, ...]
    cover_plurals: Mapping[str, str]
    bare_area_is_lights: bool
    quantifiers: frozenset[str]
    room_words: frozenset[str]
    aspects: Mapping[str, str]  # word -> aspect
    colors: Mapping[str, str]  # folded word -> word as it is written
    percent: frozenset[Phrase]
    base_words: frozenset[Phrase]
    distinctive: frozenset[str]
    common_words: frozenset[str]
    sensitive_nouns: frozenset[str]
    slot_kinds: Mapping[str, str]  # name between braces -> area, floor or name

    def tokenize(self, text: str) -> tuple[Token, ...]:
        return tokenize(text, self.sounds, self.numbers)

    def phrase(self, text: str) -> Phrase:
        return tuple(t.fold for t in self.tokenize(text))

    def are_opposite(self, one: Iterable[str], other: Iterable[str]) -> bool:
        return any(frozenset((a, b)) in self.opposites for a in one for b in other)

    def with_synonyms(
        self, actions: Mapping[str, Iterable[str]], types: Mapping[str, Iterable[str]]
    ) -> LanguagePack:
        """Return a pack that also knows the words of the user's file."""
        forms = [
            make_form(action, text, self.phrase(text), self.particles)
            for action, words in actions.items()
            for text in words
        ]
        extra = [
            TypeWord(fold(word), self.type_domain(label), None)
            for label, words in types.items()
            for word in words
        ]
        return replace(self, forms=(*self.forms, *forms), types=(*self.types, *extra))

    def type_domain(self, label: str) -> str:
        return self.type_labels.get(label, label)


def make_form(
    action: str,
    text: str,
    words: Phrase,
    particles: frozenset[str],
    needs_request: bool = False,
) -> VerbForm:
    if len(words) > 1 and words[-1] in particles:
        return VerbForm(action, words[:-1], text, needs_request, words[-1])
    return VerbForm(action, words, text, needs_request)


@lru_cache(maxsize=8)
def load_pack(code: str) -> LanguagePack:
    """Load a pack. It reads only files that come with the program."""
    raw: dict[str, Any] = load(
        files(__package__).joinpath(f"{code}.yaml").read_text(encoding="utf-8")
    )
    data = official_data(code)
    rules: dict[str, str] = data["expansion_rules"]
    lists = Intents.from_dict({"language": code, "intents": {}, "lists": data["lists"]})
    sounds = Sounds([(a, b) for a, b in raw["sounds"]], raw["confusable"])
    counting = raw["numbers"]
    numbers = Numbers(
        {fold(w): n for n, w in enumerate(counting["zero_to_nineteen"])}
        | {fold(w): n for w, n in counting["others"].items()},
        {fold(w): n for w, n in counting["tens"].items()},
        frozenset(fold(w) for w in counting["joiners"]),
    )
    particles = frozenset(raw.get("particles", []))

    def phrase(text: str) -> Phrase:
        return tuple(t.fold for t in tokenize(text, sounds, numbers))

    def texts(items: Iterable[str]) -> list[str]:
        return [text for item in items for text in expand(str(item), _LIMIT, rules=rules)[0]]

    def words(items: Iterable[str]) -> frozenset[str]:
        return frozenset(fold(text) for text in texts(items))

    def phrases(items: Iterable[str]) -> frozenset[Phrase]:
        return frozenset(phrase(text) for text in texts(items))

    also_needs = re.compile(raw["official_needs_request"])
    forms: dict[tuple[str, str], VerbForm] = {}
    for action, spec in raw["actions"].items():
        official = texts(f"<{rule}>" for rule in spec.get("rules", []))
        for text in official:
            needs = bool(also_needs.search(text))
            forms[action, text] = make_form(action, text, phrase(text), particles, needs)
        for key in ("imperative", "needs_request"):
            for text in texts(spec.get(key, [])):
                form = make_form(action, text, phrase(text), particles, key == "needs_request")
                forms.setdefault((action, text), form)
        for heard, text in spec.get("misheard", {}).items():
            forms[action, heard] = VerbForm(action, phrase(heard), text)

    types = []
    for domain, spec in raw["types"].items():
        if "official" in spec:
            pairs = list_values(lists, spec["official"])
            types += [TypeWord(fold(word), domain, kind) for word, kind in pairs]
        else:
            types += [TypeWord(fold(w), domain) for w in [*spec["singular"], *spec["plural"]]]

    guards = raw["guards"]
    guard_words = words(guards["words"])
    room_words = words([*raw["quantifiers"], *raw["here"], *raw["units"], *raw["value_links"]])
    skip_words = words(raw["skip_words"])
    return LanguagePack(
        code=code,
        sounds=sounds,
        numbers=numbers,
        skip_words=skip_words,
        templates=raw["templates"],
        forms=tuple(forms.values()),
        action_labels={fold(s["label"]): action for action, s in raw["actions"].items()}
        | {action.replace("_", " "): action for action in raw["actions"]},
        type_labels={fold(s["label"]): domain for domain, s in raw["types"].items()}
        | {domain: domain for domain in raw["types"]},
        opposites=frozenset(frozenset(pair) for pair in raw["opposites"]),
        particles=particles,
        doubtful_particles=frozenset(raw.get("doubtful_particles", [])),
        not_actions=words(raw["not_actions"]),
        final_vowel_matters=raw["final_vowel_matters"],
        past_endings=tuple(raw["past_endings"]),
        request_prefixes=phrases(raw["request_prefixes"]),
        wishes=phrases(raw["wishes"]),
        request_endings=tuple((said, order) for said, order in raw["request_endings"]),
        please=phrases(raw["please"]),
        courtesy=phrases([*raw["courtesy"], *raw["please"], *data.get("skip_words", [])]),
        subjects=words(raw["subjects"]),
        conjunctions=words(raw["conjunctions"]),
        guard_words=guard_words,
        # Short words sound like too many others.
        guard_sounds=frozenset(sounds.of(word) for word in guard_words if len(word) >= 5),
        guard_accented=frozenset(texts(guards["accented"])),
        guard_patterns=tuple(re.compile(pattern) for pattern in guards["patterns"]),
        guard_allowed=frozenset(guards["allowed"]),
        types=tuple(types),
        cover_plurals=raw["cover_plurals"],
        bare_area_is_lights=raw["bare_area_is_lights"],
        quantifiers=words(raw["quantifiers"]),
        room_words=room_words | skip_words,
        aspects={fold(word): aspect for aspect, ws in raw["aspects"].items() for word in ws},
        colors={fold(word): word for word, _ in list_values(lists, "color")},
        percent=phrases([*counting["percent"]]) | {("%",)},
        base_words=phrases(raw["base_words"]),
        distinctive=words(raw["distinctive"]),
        common_words=words(raw["common_words"]),
        sensitive_nouns=words(raw["sensitive_nouns"]),
        slot_kinds={
            fold(name): kind for kind, names in raw["names_for_slots"].items() for name in names
        },
    )

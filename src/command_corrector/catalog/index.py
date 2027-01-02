"""Indexes over the home: every name and sentence, prepared to be searched quickly."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from rapidfuzz.distance import Levenshtein
from rapidfuzz.process import extract

from ..engine.similarity import Key, compare, make_key
from ..engine.text import Token, fold
from ..grammar import official_data
from ..languages import LanguagePack
from ..user_config.models import EMPTY, UserConfig
from .models import Entity, Home
from .templates import SLOT, MissingRuleError, TemplateError, expand

MAX_PER_TEMPLATE = 400
MAX_SENTENCES = 20_000
_FIRST_LOOK = 0.55  # similarity needed to be compared in detail


@dataclass(frozen=True, slots=True)
class Name:
    """A name that can be heard, and how it is written in the final text."""

    kind: str  # entity, area or floor
    output: str
    key: Key  # without articles
    full: Key  # with them
    entities: tuple[Entity, ...] = ()
    ids: frozenset[str] = frozenset()  # areas or floors with this name


@dataclass(frozen=True, slots=True)
class Sentence:
    """A complete sentence without open parts."""

    kind: str  # trigger, custom or user
    template: str
    output: str
    key: Key
    full: Key
    words: tuple[Token, ...]


@dataclass(frozen=True, slots=True)
class OpenSentence:
    """A sentence with open parts: literal words and `{slots}` that alternate."""

    kind: str
    template: str
    text: str
    pieces: tuple[tuple[Token, ...] | str, ...]  # words, or the name of the slot


class NameTable[Entry: (Name, Sentence)]:
    """Finds the entries that resemble what was heard."""

    def __init__(self, entries: Iterable[Entry], pack: LanguagePack) -> None:
        self.entries: tuple[Entry, ...] = tuple(entries)
        self._sounds = pack.sounds
        self._by_sound: list[str] = [entry.key.sound for entry in self.entries]
        self._joined: list[str] = [entry.key.joined for entry in self.entries]

    def find(
        self, key: Key, full: Key, minimum: float, *, limit: int = 6, word_limit: float = 0.5
    ) -> list[tuple[Entry, float]]:
        """Return the entries that are similar enough, best first."""
        places = {place for _, _, place in self._look(key.sound, self._by_sound, limit)}
        if key.joined != key.sound or not places:
            places |= {place for _, _, place in self._look(key.joined, self._joined, limit)}
        found = []
        for place in places:
            entry = self.entries[place]
            score = compare(key, entry.key, self._sounds, word_limit=word_limit)
            if score < 1 and (full != key or entry.full != entry.key):
                score = max(score, compare(full, entry.full, self._sounds, word_limit=word_limit))
            if score >= minimum:
                found.append((entry, score))
        return sorted(found, key=lambda item: -item[1])

    @staticmethod
    def _look(text: str, choices: list[str], limit: int) -> list[tuple[str, float, int]]:
        return extract(
            text,
            choices,
            scorer=Levenshtein.normalized_similarity,
            score_cutoff=_FIRST_LOOK,
            limit=limit,
        )


class HomeIndex:
    """The home seen from one language, together with the user's file."""

    def __init__(
        self,
        home: Home,
        pack: LanguagePack,
        config: UserConfig = EMPTY,
        custom: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        self.home = home
        self.pack = pack
        self.warnings: list[str] = []
        self.names = NameTable(self._entity_names(config), pack)
        self.places = NameTable(self._place_names(config), pack)
        self.vocabulary = self._vocabulary()
        self._written = self._written_words()
        sentences: list[Sentence] = []
        self.open_sentences: list[OpenSentence] = []
        for kind, template, output, rules, lists in self._templates(config, custom):
            self._add(sentences, kind, template, output, rules, lists)
        if len(sentences) > MAX_SENTENCES:
            self.warnings.append(f"only the first {MAX_SENTENCES} sentences are used")
        known = {s.key.fold for s in sentences if s.kind != "user"}
        if repeated := sum(s.kind == "user" and s.key.fold in known for s in sentences):
            self.warnings.append(
                f"sentences: {repeated} can be deleted from your file, Home Assistant has them"
            )
        self.sentences = NameTable(sentences[:MAX_SENTENCES], pack)
        self.sentence_sounds = self._sentence_sounds(sentences)
        self.lists = {
            name: NameTable((self._name("value", v, out) for v, out in values.items()), pack)
            for name, values in config.lists.items()
        }

    def keys(self, tokens: tuple[Token, ...]) -> tuple[Key, Key]:
        """Return the keys of some words without and with articles."""
        content = tuple(t for t in tokens if t.fold not in self.pack.skip_words)
        full = make_key(tokens, self.pack.sounds)
        if not content or len(content) == len(tokens):
            return full, full
        return make_key(content, self.pack.sounds), full

    def is_other_word(self, tokens: Sequence[Token], text: Key) -> bool:
        """Tell whether some word was heard perfectly and is not in the name it resembles.

        "bathroom" is close to "bedroom" in letters and in sound, but it is not a mistake.
        """
        known = self.pack.common_words
        if len(tokens) == len(text.word_sizes):
            # With words split in half ("back you um"), a piece may be a word by chance.
            known |= self._written
        return any(
            token.fold in known and token.fold.rstrip("s") not in text.fold for token in tokens
        )

    def in_place(self, entity: Entity, place: Name) -> bool:
        """Tell whether an entity is in an area or on a floor."""
        area = self.home.areas_by_id.get(entity.area_id or "")
        if area is None:
            return False
        return (area.area_id if place.kind == "area" else area.floor_id) in place.ids

    def _name(self, kind: str, text: str, output: str | None = None, **more: Any) -> Name:
        key, full = self.keys(self.pack.tokenize(text))
        return Name(kind, output or text, key, full, **more)

    def _entity_names(self, config: UserConfig) -> Iterable[Name]:
        groups: dict[str, tuple[str, list[Entity]]] = {}
        for entity in self.home.entities:
            for name in entity.names:
                groups.setdefault(name.strip().casefold(), (name.strip(), []))[1].append(entity)
        for text, entities in groups.values():
            yield self._name("entity", text, entities=tuple(entities))
        for official, others in config.aliases.items():
            if group := groups.get(official.strip().casefold()):
                for other in others:
                    yield self._name("entity", other, group[0], entities=tuple(group[1]))
            elif official.strip().casefold() not in self._place_ids():
                self.warnings.append(f"aliases: {official!r} is not a name Assist knows")

    def _place_ids(self) -> dict[str, tuple[str, str, set[str]]]:
        places: dict[str, tuple[str, str, set[str]]] = {}
        for area in self.home.areas:
            for name in area.names:
                key = name.strip().casefold()
                places.setdefault(key, ("area", name.strip(), set()))[2].add(area.area_id)
        for floor in self.home.floors:
            for name in floor.names:
                key = name.strip().casefold()
                places.setdefault(key, ("floor", name.strip(), set()))[2].add(floor.floor_id)
        return places

    def _place_names(self, config: UserConfig) -> Iterable[Name]:
        places = self._place_ids()
        for kind, text, ids in places.values():
            yield self._name(kind, text, ids=frozenset(ids))
        for official, others in config.aliases.items():
            if place := places.get(official.strip().casefold()):
                kind, text, ids = place
                for other in others:
                    yield self._name(kind, other, text, ids=frozenset(ids))

    def _vocabulary(self) -> frozenset[str]:
        """Return the words that name something in this home."""
        texts = [entry.output for entry in (*self.names.entries, *self.places.entries)]
        return frozenset(
            token.sound
            for text in texts
            for token in self.pack.tokenize(text)
            if len(token.fold) >= 3 and token.fold not in self.pack.skip_words
        )

    def _sentence_sounds(self, sentences: Iterable[Sentence]) -> frozenset[str]:
        """Return the words of the automations, as they sound. The user's file repeats names."""
        words = [word for s in sentences if s.kind != "user" for word in s.words]
        for sentence in self.open_sentences:
            if sentence.kind != "user":
                words += [
                    w for piece in sentence.pieces if not isinstance(piece, str) for w in piece
                ]
        return frozenset(w.sound for w in words if len(w.fold) >= 4)

    def _written_words(self) -> frozenset[str]:
        texts = [entry.output for entry in (*self.names.entries, *self.places.entries)]
        words = {token.fold for text in texts for token in self.pack.tokenize(text)}
        return frozenset(word for word in words if len(word) >= 4 and not word.isdecimal())

    def _templates(
        self, config: UserConfig, custom: Sequence[Mapping[str, Any]]
    ) -> Iterable[tuple[str, str, str | None, Mapping[str, str], Mapping[str, Sequence[str]]]]:
        for template in self.home.triggers:
            yield "trigger", template, None, {}, {}
        for sentence in config.sentences:
            yield "user", sentence.text, sentence.output, {}, {}
        for document in custom:
            rules = document.get("expansion_rules") or {}
            lists = {
                name: [v if isinstance(v, str) else str(v.get("in", "")) for v in spec["values"]]
                for name, spec in (document.get("lists") or {}).items()
                if isinstance(spec, dict) and isinstance(spec.get("values"), list)
            }
            for intent in (document.get("intents") or {}).values():
                for data in intent.get("data") or []:
                    for template in data.get("sentences") or []:
                        yield "custom", str(template), None, rules, lists

    def _add(
        self,
        sentences: list[Sentence],
        kind: str,
        template: str,
        output: str | None,
        rules: Mapping[str, str],
        lists: Mapping[str, Sequence[str]],
    ) -> None:
        borrowed = False  # it uses the rules that come with Home Assistant, such as <turn>
        try:
            try:
                texts, truncated = expand(template, MAX_PER_TEMPLATE, rules=rules, lists=lists)
            except MissingRuleError:
                if kind != "custom":
                    raise
                borrowed = True
                rules = {**official_data(self.pack.code)["expansion_rules"], **rules}
                texts, truncated = expand(template, MAX_PER_TEMPLATE, rules=rules, lists=lists)
        except TemplateError as error:
            self.warnings.append(f"{kind} sentence left out: {error}")
            return
        if borrowed:
            # "<turn> {name}" is an ordinary command. Those are read word by word, and
            # confirmed with the devices that were asked for, which is safer.
            texts = [text for text in texts if not self._is_command(text)]
        if truncated and texts:
            self.warnings.append(
                f"a {kind} sentence has more than {MAX_PER_TEMPLATE} variants; the rest are ignored"
            )
        for text in texts:
            if SLOT.search(text):
                self.open_sentences.append(self._open(kind, template, text))
                continue
            words = self.pack.tokenize(text)
            if words:
                key, full = self.keys(words)
                sentences.append(Sentence(kind, template, output or text, key, full, words))

    def _is_command(self, text: str) -> bool:
        """Tell whether the open part of a sentence is a device, an area or a floor."""
        return any(fold(slot) in self.pack.slot_kinds for slot in SLOT.findall(text))

    def _open(self, kind: str, template: str, text: str) -> OpenSentence:
        pieces: list[tuple[Token, ...] | str] = []
        position = 0
        for match in SLOT.finditer(text):
            if words := self.pack.tokenize(text[position : match.start()]):
                pieces.append(words)
            pieces.append(match.group(1))
            position = match.end()
        if words := self.pack.tokenize(text[position:]):
            pieces.append(words)
        return OpenSentence(kind, template, text, tuple(pieces))


def is_sensitive_text(text: str, pack: LanguagePack) -> bool:
    """Tell whether a sentence names something delicate, such as a gate or a lock."""
    return any(fold(token.text) in pack.sensitive_nouns for token in pack.tokenize(text))

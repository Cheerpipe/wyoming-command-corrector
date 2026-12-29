"""Reading a user file. A bad entry is left out with its line; the rest still counts."""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

import yaml

from ..catalog.templates import SLOT, TemplateError, expand
from ..engine.text import fold
from ..languages import LanguagePack
from ..plain_yaml import PlainLoader
from .models import Thresholds, UserConfig, UserSentence

MAX_VARIANTS = 400  # per sentence
MAX_SENTENCES = 10_000  # per file
# Parts that the old proxy filled with the names of the home. The engine already does it.
AUTOMATIC = frozenset(
    {"area", "areas", "floor", "floors", "name", "names", "entity", "entities", "device"}
    | {"devices", "light", "switch", "scene", "script", "cover", "fan", "climate"}
    | {"media_player", "vacuum", "lock", "input_boolean"}
)
SECTIONS = (
    "replacements",
    "aliases",
    "synonyms",
    "sentences",
    "lists",
    "never_correct",
    "thresholds",
)
LEGACY = ("expansion_rules", "no_correct_patterns", "language")


class UnreadableFileError(ValueError):
    """The file as a whole cannot be read, so the previous version must stay in use."""


@dataclass(frozen=True, slots=True)
class Problem:
    """Something in the file that needs the attention of its author."""

    line: int
    message: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.message}" if self.line else self.message


@dataclass(frozen=True, slots=True)
class _Item:
    """A piece of the file that remembers its line."""

    line: int
    value: Any
    node: yaml.Node


class _Reader:
    def __init__(self, text: str, pack: LanguagePack) -> None:
        self.pack = pack
        self.problems: list[Problem] = []
        self._loader = PlainLoader(text)
        self.root = self._loader.get_single_node()

    def warn(self, item: _Item | int, message: str) -> None:
        self.problems.append(Problem(item if isinstance(item, int) else item.line, message))

    def item(self, node: yaml.Node) -> _Item | None:
        line = node.start_mark.line + 1
        try:
            return _Item(line, self._loader.construct_object(node, deep=True), node)
        except yaml.MarkedYAMLError as error:
            where = error.problem_mark.line + 1 if error.problem_mark else line
            self.warn(where, error.problem or "this entry cannot be read")
            return None

    def pairs(self, node: yaml.Node, section: str) -> Iterator[tuple[str, _Item]]:
        """Go through `key: value` entries. If a key is repeated, the last one stays."""
        line = node.start_mark.line + 1
        if _is_empty(node):
            return
        if not isinstance(node, yaml.MappingNode):
            self.warn(line, f"{section}: it should be a group of `name: value` lines")
            return
        found: dict[str, _Item] = {}
        for key_node, value_node in node.value:
            key = str(getattr(key_node, "value", "")).strip()
            value = self.item(value_node)
            if not key or value is None:
                continue
            value = _Item(key_node.start_mark.line + 1, value.value, value.node)
            if key in found:
                self.warn(value, f"{section}: {key!r} is repeated; only the last one is used")
            found[key] = value
        yield from found.items()

    def values(self, node: yaml.Node, section: str) -> Iterator[_Item]:
        """Go through the entries of a list; a single text is a list of one."""
        if _is_empty(node):
            return
        if isinstance(node, yaml.MappingNode):
            self.warn(node.start_mark.line + 1, f"{section}: it should be a list")
            return
        for child in node.value if isinstance(node, yaml.SequenceNode) else [node]:
            if (item := self.item(child)) is not None:
                yield item

    def texts(self, node: yaml.Node, section: str) -> Iterator[tuple[int, str]]:
        for item in self.values(node, section):
            if isinstance(item.value, (str, int, float)) and str(item.value).strip():
                yield item.line, str(item.value).strip()
            else:
                self.warn(item, f"{section}: a text was expected here")


def load_user_config(text: str, pack: LanguagePack) -> tuple[UserConfig, list[Problem]]:
    """Read a user file. Raises `UnreadableFileError` when it is not valid YAML."""
    try:
        reader = _Reader(text, pack)
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark or error.context_mark
        if "end of stream" in (error.problem or ""):
            mark = error.context_mark or mark  # where the quote or bracket was opened
        line = f"line {mark.line + 1}: " if mark else ""
        raise UnreadableFileError(f"{line}{error.problem or 'it is not valid YAML'}") from error
    except yaml.YAMLError as error:
        raise UnreadableFileError(str(error).splitlines()[0]) from error
    if reader.root is None or _is_empty(reader.root):
        return UserConfig(), reader.problems
    if not isinstance(reader.root, yaml.MappingNode):
        raise UnreadableFileError("line 1: it should have sections such as `aliases:`")

    sections: dict[str, list[yaml.Node]] = defaultdict(list)
    for key_node, value_node in reader.root.value:
        name = str(getattr(key_node, "value", ""))
        line = key_node.start_mark.line + 1
        if name not in SECTIONS and name not in LEGACY:
            reader.warn(line, f"there is no section called {name!r}, so it is ignored")
        elif name in sections:
            reader.warn(line, f"the section {name!r} appears twice; both are used")
        sections[name].append(value_node)

    def each[Result](
        section: str, read: Callable[[_Reader, yaml.Node], Iterable[Result]]
    ) -> list[Result]:
        return [result for node in sections[section] for result in read(reader, node)]

    actions, types = _synonyms(reader, sections["synonyms"])
    lists = dict(each("lists", _lists))
    rules = {name: f"{{{name}}}" for name in AUTOMATIC} | {
        name: str(item.value)
        for node in sections["expansion_rules"]
        for name, item in reader.pairs(node, "expansion_rules")
        if isinstance(item.value, str)
    }
    config = UserConfig(
        replacements=dict(each("replacements", _replacements)),
        aliases=dict(each("aliases", _aliases)),
        actions=actions,
        types=types,
        sentences=_sentences(reader, sections["sentences"], rules, lists),
        lists=lists,
        never_correct=tuple(
            text
            for node in sections["never_correct"]
            for _, text in reader.texts(node, "never_correct")
        ),
        never_patterns=tuple(each("no_correct_patterns", _patterns)),
        thresholds=_thresholds(reader, sections["thresholds"]),
    )
    reader.problems.sort(key=lambda problem: problem.line)
    return config, reader.problems


def _is_empty(node: yaml.Node) -> bool:
    return isinstance(node, yaml.ScalarNode) and node.tag == "tag:yaml.org,2002:null"


def _replacements(reader: _Reader, node: yaml.Node) -> Iterator[tuple[str, str]]:
    for wrong, item in reader.pairs(node, "replacements"):
        if isinstance(item.value, (str, int, float)) and reader.pack.tokenize(wrong):
            yield wrong, str(item.value).strip()
        else:
            reader.warn(item, f"replacements: {wrong!r} needs the text that replaces it")


def _aliases(reader: _Reader, node: yaml.Node) -> Iterator[tuple[str, tuple[str, ...]]]:
    for name, item in reader.pairs(node, "aliases"):
        if others := tuple(text for _, text in reader.texts(item.node, "aliases")):
            yield name, others


def _patterns(reader: _Reader, node: yaml.Node) -> Iterator[str]:
    for line, text in reader.texts(node, "no_correct_patterns"):
        try:
            re.compile(text)
        except re.error as error:
            reader.warn(line, f"no_correct_patterns: the expression is not valid ({error})")
        else:
            yield text


def _synonyms(
    reader: _Reader, nodes: list[yaml.Node]
) -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    pack = reader.pack
    actions: dict[str, list[str]] = defaultdict(list)
    types: dict[str, list[str]] = defaultdict(list)
    meanings: dict[tuple[str, ...], set[str]] = defaultdict(set)
    for form in pack.forms:
        meanings[(*form.words, form.particle) if form.particle else form.words].add(form.action)
    entries: list[tuple[int, str, str]] = []
    for node in nodes:
        for label, item in reader.pairs(node, "synonyms"):
            if action := pack.action_labels.get(fold(label)):
                entries += [(n, action, t) for n, t in reader.texts(item.node, "synonyms")]
            elif domain := pack.type_labels.get(fold(label)):
                types[domain] += [t for _, t in reader.texts(item.node, "synonyms")]
            else:
                reader.warn(item, f"synonyms: {label!r} is not an action or a type")
    for _, action, text in entries:
        meanings[pack.phrase(text)].add(action)
    for line, action, text in entries:
        if pack.are_opposite([action], meanings[pack.phrase(text)]):
            reader.warn(line, f"synonyms: {text!r} would mean two opposite things; it is ignored")
        elif pack.phrase(text):
            actions[action].append(text)
    return (
        {action: tuple(texts) for action, texts in actions.items()},
        {domain: tuple(texts) for domain, texts in types.items()},
    )


def _lists(reader: _Reader, node: yaml.Node) -> Iterator[tuple[str, dict[str, str]]]:
    """Read lists as `name: [a, b]`, or in the old way: `name: {values: [{in: a, out: b}]}`."""
    for name, item in reader.pairs(node, "lists"):
        values_node = item.node
        if isinstance(values_node, yaml.MappingNode):
            inner = dict(reader.pairs(values_node, "lists"))
            if "values" not in inner:
                reader.warn(item, f"lists: {name!r} has no values")
                continue
            values_node = inner["values"].node
        values: dict[str, str] = {}
        for value in reader.values(values_node, "lists"):
            heard = written = value.value
            if isinstance(value.value, dict):
                heard = value.value.get("in")
                written = value.value.get("out", heard)
            if heard is None or isinstance(heard, (dict, list)) or isinstance(written, dict | list):
                reader.warn(value, f"lists: a value of {name!r} is not a text")
                continue
            try:
                texts, _ = expand(str(heard), MAX_VARIANTS)
            except TemplateError as error:
                reader.warn(value, f"lists: a value of {name!r} cannot be read ({error})")
                continue
            for text in texts:
                values[text] = text if written is heard else str(written)
        if values:
            yield name, values


def _sentences(
    reader: _Reader, nodes: list[yaml.Node], rules: dict[str, str], lists: dict[str, dict[str, str]]
) -> tuple[UserSentence, ...]:
    found: dict[str, UserSentence] = {}
    automatic = 0
    items = [item for node in nodes for item in reader.values(node, "sentences")]
    for item in items:
        said, written = item.value, None
        if isinstance(item.value, dict):
            said, written = item.value.get("in"), item.value.get("out")
        templates = said if isinstance(said, list) else [said]
        if not all(isinstance(t, str) and t.strip() for t in templates) or not templates:
            reader.warn(item, "sentences: a text was expected, or `in` and `out`")
            continue
        for template in templates:
            try:
                texts, truncated = expand(template, MAX_VARIANTS, rules=rules)
            except TemplateError as error:
                reader.warn(item, f"sentences: it cannot be read ({error})")
                continue
            names = {name for text in texts for name in SLOT.findall(text)} - lists.keys()
            if names & AUTOMATIC:
                automatic += 1
                continue
            for name in sorted(names):
                reader.warn(item, f"sentences: the list {name!r} does not exist")
            for text in texts:
                for heard, output in _fill(text, str(written) if written else None, lists):
                    found.setdefault(heard, UserSentence(heard, output))
                    truncated = truncated or len(found) > MAX_SENTENCES
            if truncated:
                reader.warn(item, "sentences: it has too many variants; only some are used")
        if len(found) > MAX_SENTENCES:
            break
    if automatic:
        reader.warn(
            0,
            f"sentences: {automatic} left out because they are not needed. Commands with the names"
            " of your devices and areas already come from Home Assistant",
        )
    return tuple(list(found.values())[:MAX_SENTENCES])


def _fill(
    text: str, output: str | None, lists: dict[str, dict[str, str]]
) -> list[tuple[str, str | None]]:
    """Replace the lists of the user by their values, in what is heard and in what is written."""
    pairs = [(text, output or text)]
    for name in dict.fromkeys(SLOT.findall(text)):
        if name in lists:
            slot = f"{{{name}}}"
            pairs = [
                (said.replace(slot, heard), written.replace(slot, value))
                for said, written in pairs
                for heard, value in lists[name].items()
            ][:MAX_VARIANTS]
    return [(said, None if written == said else written) for said, written in pairs]


def _thresholds(reader: _Reader, nodes: list[yaml.Node]) -> Thresholds:
    values: dict[str, float] = {}
    for node in nodes:
        for name, item in reader.pairs(node, "thresholds"):
            if name not in Thresholds.__dataclass_fields__:
                reader.warn(item, f"thresholds: {name!r} is not one of name, area or sentence")
            elif isinstance(item.value, bool) or not isinstance(item.value, (int, float)):
                reader.warn(item, f"thresholds: {name!r} should be a number from 0 to 1")
            elif not 0 <= item.value <= 1:
                reader.warn(item, f"thresholds: {name!r} should be between 0 and 1")
            else:
                values[name] = float(item.value)
    return Thresholds(**values)

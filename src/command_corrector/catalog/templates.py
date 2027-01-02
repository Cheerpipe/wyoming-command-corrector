"""Expanding sentence templates such as `[start] (reading|story) time` within a limit."""

import re
from collections.abc import Callable, Mapping, Sequence
from itertools import permutations

from hassil.expression import (
    Alternative,
    Expression,
    Group,
    ListReference,
    Permutation,
    RuleReference,
    TextChunk,
)
from hassil.intents import Intents, TextSlotList
from hassil.parse_expression import parse_sentence
from hassil.parser import ParseError

SLOT = re.compile(r"\{([^{}]+)\}")
type Resolver = Callable[[str], Sequence[str] | None]


class TemplateError(ValueError):
    """The template cannot be read, or it uses a rule that does not exist."""


class MissingRuleError(TemplateError):
    """The template uses a rule that is not among the ones that were given."""


def expand(
    template: str,
    limit: int,
    *,
    rules: Mapping[str, str] | None = None,
    lists: Mapping[str, Sequence[str]] | None = None,
) -> tuple[list[str], bool]:
    """Return the sentences of a template and whether some were left out because of the limit.

    Lists that are not known stay as `{name}`.
    """
    parsed: dict[str, Expression] = {}

    def parse(text: str) -> Expression:
        try:
            return parse_sentence(text).expression
        except (ParseError, ValueError) as error:
            raise TemplateError(str(error)) from error

    def rule(name: str) -> Expression:
        if name not in parsed:
            if rules is None or name not in rules:
                raise MissingRuleError(f"the rule <{name}> does not exist")
            parsed[name] = parse(rules[name])
        return parsed[name]

    truncated = False

    def cut(items: list[str]) -> list[str]:
        nonlocal truncated
        unique = list(dict.fromkeys(items))
        truncated = truncated or len(unique) > limit
        return unique[:limit]

    def walk(expression: Expression, depth: int) -> list[str]:
        if depth > 30:
            raise TemplateError("the rules refer to each other without end")
        if isinstance(expression, TextChunk):
            return [expression.original_text]
        if isinstance(expression, ListReference):
            values = (lists or {}).get(expression.list_name)
            return [f"{{{expression.slot_name}}}"] if values is None else cut(list(values))
        if isinstance(expression, RuleReference):
            return walk(rule(expression.rule_name), depth + 1)
        if isinstance(expression, Alternative):
            return cut([text for item in expression.items for text in walk(item, depth + 1)])
        if isinstance(expression, Permutation):
            found: list[str] = []
            for order in permutations(expression.items):
                found += product([walk(item, depth + 1) for item in order], " ")
                if len(found) > limit:
                    break
            return cut(found)
        if isinstance(expression, Group):
            return product([walk(item, depth + 1) for item in expression.items], "")
        raise TemplateError(f"unexpected expression {type(expression).__name__}")

    def product(options: list[list[str]], joiner: str) -> list[str]:
        texts = [""]
        for choices in options:
            texts = cut([f"{text}{joiner}{choice}" for text in texts for choice in choices])
        return texts

    sentences = [" ".join(text.split()) for text in walk(parse(template), 0)]
    return [text for text in dict.fromkeys(sentences) if text], truncated


def list_values(intents: Intents, name: str) -> list[tuple[str, str]]:
    """Return every way of saying the values of a text list, next to its value."""
    slot_list = intents.slot_lists[name]
    if not isinstance(slot_list, TextSlotList):
        raise TypeError(f"{name} is not a list of texts")
    pairs = []
    for value in slot_list.values:
        expression = value.text_in
        pairs += [(" ".join(text.split()), str(value.value_out)) for text in _plain(expression)]
    return pairs


def _plain(expression: Expression) -> list[str]:
    if isinstance(expression, TextChunk):
        return [expression.original_text]
    if isinstance(expression, Alternative):
        return [text for item in expression.items for text in _plain(item)]
    if isinstance(expression, Group):
        texts = [""]
        for item in expression.items:
            texts = [a + b for a in texts for b in _plain(item)]
        return texts
    raise TemplateError(f"unexpected expression {type(expression).__name__}")

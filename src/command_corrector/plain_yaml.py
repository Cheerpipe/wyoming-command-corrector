"""Reading YAML the way people write it.

PyYAML follows YAML 1.1, where the words `no`, `on` and `off` are booleans. In files made of
words, `never_correct: [no]` has to be the word "no". Only `true` and `false` are booleans here.
Repeated keys, which YAML silently merges, are reported with their line.
"""

import re
from collections.abc import Hashable
from typing import Any

import yaml


class RepeatedKeyError(yaml.MarkedYAMLError):
    """The same key appears twice, so one of them would be lost."""


class PlainLoader(yaml.SafeLoader):
    """A safe loader with plain words and without repeated keys."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, Any]:
        seen: set[Hashable] = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=True)
            if isinstance(key, Hashable) and key in seen:
                raise RepeatedKeyError(
                    problem=f"the key {key!r} appears twice", problem_mark=key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep)


PlainLoader.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:bool"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
PlainLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile("^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
)


def load(text: str) -> Any:
    """Parse a document. Raises `yaml.YAMLError` with the line when it is not valid."""
    return yaml.load(text, Loader=PlainLoader)  # noqa: S506 - it derives from the safe one

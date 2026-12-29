"""The packs are checked against the official grammar, not against our memory."""

import pytest

from accuracy import load_home
from command_corrector.grammar import LocalGrammar
from command_corrector.languages import AVAILABLE, load_pack
from command_corrector.plain_yaml import RepeatedKeyError, load

DOMAIN = {
    "activate": "scene",
    "run": "script",
    "open": "cover",
    "close": "cover",
    "unlock": "lock",
    "volume": "media_player",
    "pause": "media_player",
    "return": "vacuum",
}


@pytest.mark.parametrize("language", AVAILABLE)
def test_every_final_sentence_is_official(language: str) -> None:
    home, pack = load_home(language), load_pack(language)
    grammar = LocalGrammar(language, home)
    color = next(iter(pack.colors.values()))
    for key, template in pack.templates.items():
        action = key.removesuffix("_floor").removesuffix("_area")
        domain = DOMAIN.get(action, "light")
        entity = next(
            e
            for e in home.entities
            if e.entity_id.startswith(domain) and (e.area_id or not key.endswith("_area"))
        )
        area = home.areas_by_id[entity.area_id].names[0] if entity.area_id else ""
        kind = next(iter(pack.cover_plurals))
        if key.startswith("covers"):
            entity = next(e for e in home.entities if e.device_class in pack.cover_plurals)
            kind = entity.device_class or ""
            area = home.areas_by_id[entity.area_id or ""].names[0]
        if key.endswith("_floor"):
            area = home.floors[0].names[0]
        text = template.format(
            name=entity.names[0],
            area=area,
            type=pack.cover_plurals[kind],
            value=color if key.startswith("color") else 40,
        )
        understood = grammar.understand(text)
        assert understood is not None, (key, text)
        assert entity.entity_id in understood.targets or key.endswith("_floor"), (key, text)


@pytest.mark.parametrize("language", AVAILABLE)
def test_no_verb_means_two_opposite_things(language: str) -> None:
    pack = load_pack(language)
    for form in pack.forms:
        for other in pack.forms:
            if (form.words, form.particle) == (other.words, other.particle):
                assert not pack.are_opposite([form.action], [other.action]), form.text


def test_plain_words_are_not_booleans() -> None:
    """YAML 1.1 reads `no`, `on` and `off` as booleans, which silently breaks lists of words."""
    assert load("[no, on, off, yes, true]") == ["no", "on", "off", "yes", True]
    assert "no" in load_pack("es").guard_words
    assert {"on", "off"} <= load_pack("en").particles


def test_repeated_keys_are_reported_with_their_line() -> None:
    with pytest.raises(RepeatedKeyError) as error:
        load("aliases:\n  a: [b]\nlists: {}\naliases: {}\n")
    assert error.value.problem_mark is not None
    assert error.value.problem_mark.line == 3

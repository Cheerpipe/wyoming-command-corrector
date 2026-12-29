"""The phrase sets and the measuring instrument are sound."""

import pytest

from accuracy import (
    LANGUAGES,
    do_nothing,
    load_home,
    load_phrases,
    measure,
    understand,
)
from command_corrector.grammar import LocalGrammar

GROUPS = {"correct", "chat", "other_devices", "open_wildcards", "danger", "sensitive"}


@pytest.mark.parametrize("language", LANGUAGES)
def test_size_and_reserve(language: str) -> None:
    tuning, reserved = (load_phrases(language, part) for part in ("tuning", "reserved"))
    for wanted in (True, False):
        chosen = [
            [p for p in part if (p.want is not None) is wanted] for part in (tuning, reserved)
        ]
        total = sum(map(len, chosen))
        assert total >= 150
        assert 0.28 <= len(chosen[1]) / total <= 0.32
    assert not {p.said for p in tuning} & {p.said for p in reserved}
    assert {p.group for p in reserved} >= GROUPS
    assert len(load_home(language).entities) >= 40


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("part", ["tuning", "reserved"])
def test_references_are_understood(language: str, part: str) -> None:
    judge = LocalGrammar(language, load_home(language))
    for number, phrase in enumerate(load_phrases(language, part)):
        reference = phrase.said if phrase.group == "correct" else phrase.want
        if reference is not None:
            assert understand(judge, reference), f"{part} phrase {number} ({phrase.group})"


@pytest.mark.parametrize("language", LANGUAGES)
def test_doing_nothing_is_a_credible_start(language: str) -> None:
    report = measure(do_nothing, language, "tuning")
    assert report.solved_rate < 0.15
    assert not report.acted
    assert not report.armed
    assert not report.altered_correct

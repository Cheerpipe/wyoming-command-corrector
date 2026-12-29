"""The goals of the plan, checked on every change. The reserved phrases only give totals."""

import pytest

from accuracy import LANGUAGES, full_path, measure
from speed import times

P95_MS = 5
SLOW_MACHINE = 4  # shared CI machines; `tests/speed.py` gives the real numbers


@pytest.mark.parametrize("part", ["tuning", "reserved"])
@pytest.mark.parametrize("language", LANGUAGES)
def test_accuracy(language: str, part: str) -> None:
    report = measure(full_path(language), language, part)
    assert report.solved_rate >= 0.94
    assert report.acted_rate <= 0.026
    assert not report.inverted
    assert not report.armed
    assert report.altered_correct == 0


@pytest.mark.parametrize("language", LANGUAGES)
def test_speed_with_500_entities(language: str) -> None:
    _, spent = times(language)
    assert sorted(spent)[int(len(spent) * 0.95)] < P95_MS * SLOW_MACHINE

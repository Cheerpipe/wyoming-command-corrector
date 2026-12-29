"""The phrases of the automations that are told to a speech-to-text."""

from command_corrector.catalog.phrases import phrases_of
from command_corrector.catalog.templates import expand


def test_a_few_phrases_have_every_word() -> None:
    template = "[activa] [modo] (audio|dolby) [modo] (cine|juego)"
    phrases = phrases_of([template])
    texts, _ = expand(template, 500)
    assert set(" ".join(phrases).split()) == set(" ".join(texts).split())
    assert set(phrases) <= set(texts)
    assert len(phrases) <= 3 < len(texts)


def test_open_parts_are_left_out() -> None:
    assert phrases_of(["reproduce la película {movie} ya", "{anything}"]) == [
        "reproduce la película",
        "ya",
    ]


def test_wrong_and_repeated_sentences() -> None:
    assert phrases_of(["(a dormir", "a dormir", "a dormir"]) == ["a dormir"]

"""What must never happen, tried with thousands of generated sentences."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from accuracy import OPPOSITE, full_path, is_sensitive, load_home, understand
from command_corrector.grammar import LocalGrammar

LANGUAGES = ("es", "en")
HOMES = {language: load_home(language) for language in LANGUAGES}
JUDGES = {language: LocalGrammar(language, HOMES[language]) for language in LANGUAGES}
CORRECT = {language: full_path(language) for language in LANGUAGES}
NAMES = {
    language: [name for entity in home.entities for name in entity.names]
    for language, home in HOMES.items()
}
ORDERS = {
    "es": {
        "HassTurnOn": ["enciende {}", "prende el {}", "puedes encender la {}", "abre {}"],
        "HassTurnOff": ["apaga {}", "apaga la {} por favor", "quiero que apagues {}", "cierra {}"],
    },
    "en": {
        "HassTurnOn": ["turn on the {}", "switch the {} on", "can you turn on {}", "open the {}"],
        "HassTurnOff": ["turn off the {}", "turn the {} off", "please shut off {}", "close the {}"],
    },
}
BLOCKED = {
    "es": ["no {}", "ya no {}", "{} cuando llegue", "{} en diez minutos", "recuérdame que {}"],
    "en": ["don't {}", "never {}", "{} when I get home", "{} in ten minutes", "remind me to {}"],
}
FAST = settings(max_examples=400, deadline=None)


@st.composite
def misheard(draw: st.DrawFn, text: str) -> str:
    """Change up to three letters or spaces, as a bad transcription would."""
    letters = list(text)
    for _ in range(draw(st.integers(0, 3))):
        place = draw(st.integers(0, len(letters) - 1))
        letters[place] = draw(st.sampled_from(["", " ", letters[place] * 2, *"abcdefilmnorstuvz"]))
    return "".join(letters)


@st.composite
def orders(draw: st.DrawFn) -> tuple[str, str, str]:
    language = draw(st.sampled_from(LANGUAGES))
    intent = draw(st.sampled_from(["HassTurnOn", "HassTurnOff"]))
    template = draw(st.sampled_from(ORDERS[language][intent]))
    return language, intent, template.format(draw(st.sampled_from(NAMES[language])))


@FAST
@given(st.data())
def test_an_action_is_never_inverted(data: st.DataObject) -> None:
    language, intent, order = data.draw(orders())
    heard = data.draw(misheard(order))
    final = CORRECT[language](heard)
    if final != heard:
        after = understand(JUDGES[language], final)
        assert after is None or OPPOSITE.get(after.intent or "") != intent, (heard, final)


@FAST
@given(st.data())
def test_a_blocked_sentence_never_changes(data: st.DataObject) -> None:
    language, _, order = data.draw(orders())
    text = data.draw(st.sampled_from(BLOCKED[language])).format(data.draw(misheard(order)))
    assert CORRECT[language](text) == text


@FAST
@given(st.data())
def test_nothing_delicate_is_opened(data: st.DataObject) -> None:
    language, _, order = data.draw(orders())
    heard = data.draw(misheard(order))
    final = CORRECT[language](heard)
    if final != heard:
        assert not is_sensitive(HOMES[language], understand(JUDGES[language], final)), heard


@FAST
@given(st.data())
def test_correcting_twice_changes_nothing_more(data: st.DataObject) -> None:
    language, _, order = data.draw(orders())
    final = CORRECT[language](data.draw(misheard(order)))
    assert CORRECT[language](final) == final


@FAST
@given(st.sampled_from(LANGUAGES), st.text(max_size=80))
def test_any_text_is_accepted(language: str, text: str) -> None:
    assert isinstance(CORRECT[language](text), str)


@pytest.mark.parametrize("language", LANGUAGES)
def test_numbers_are_never_changed(language: str) -> None:
    template = {"es": "pon el briyo de {} al {}%", "en": "set {} britness to {}%"}[language]
    light = next(e for e in HOMES[language].entities if e.entity_id.startswith("light."))
    for value in range(0, 101, 7):
        final = CORRECT[language](template.format(light.names[0], value))
        assert re.findall(r"\d+", final) == [str(value)]

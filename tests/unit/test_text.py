import pytest

from command_corrector.engine.similarity import compare, make_key
from command_corrector.engine.text import fold
from command_corrector.languages import load_pack


def test_fold_drops_accents_and_apostrophes() -> None:
    assert fold("ÁRBOL ñandú don't") == "arbol nandu dont"


@pytest.mark.parametrize(
    ("language", "text", "numbers"),
    [
        ("es", "treinta y cinco por ciento", [35, 100]),
        ("es", "foco uno", [1]),
        ("es", "veintidós", [22]),
        ("en", "forty five percent", [45]),
        ("en", "lamp 2", [2]),
        ("en", "one hundred", [1, 100]),
    ],
)
def test_numbers_become_one_token(language: str, text: str, numbers: list[int]) -> None:
    tokens = load_pack(language).tokenize(text)
    assert [t.number for t in tokens if t.number is not None] == numbers


def test_tokens_keep_their_place_in_the_original() -> None:
    text = "¿Está  encendida la lámpara?"
    assert [text[t.start : t.end].lower() for t in load_pack("es").tokenize(text)] == [
        "está",
        "encendida",
        "la",
        "lámpara",
    ]


def similarity(language: str, one: str, other: str) -> float:
    pack = load_pack(language)
    return compare(
        make_key(pack.tokenize(one), pack.sounds),
        make_key(pack.tokenize(other), pack.sounds),
        pack.sounds,
    )


@pytest.mark.parametrize(
    ("language", "one", "other"),
    [
        ("es", "belador", "velador"),
        ("es", "cosina", "cocina"),
        ("es", "kafetera", "cafetera"),
        ("es", "yave", "llave"),
        ("es", "ornamento", "hornamento"),
        ("en", "nite lite", "night light"),
        ("en", "kiten", "kitten"),
        ("en", "fone", "phone"),
    ],
)
def test_words_that_sound_alike(language: str, one: str, other: str) -> None:
    assert similarity(language, one, other) >= 0.97


@pytest.mark.parametrize(
    ("language", "one", "other"),
    [
        ("es", "velador", "ventilador"),
        ("es", "foco 1", "foco 2"),
        ("es", "repisa izquierda", "repisa derecha"),
        ("en", "left shelf", "right shelf"),
        ("en", "lamp 1", "lamp 2"),
    ],
)
def test_different_names_stay_apart(language: str, one: str, other: str) -> None:
    assert similarity(language, one, other) < 0.75


def test_a_long_name_does_not_hide_a_different_word() -> None:
    assert similarity("es", "lámpara grande del comedor", "lámpara grande del balcón") < 0.6

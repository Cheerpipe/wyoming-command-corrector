"""The behavior that the design promises, one rule at a time."""

import pytest

from command_corrector.catalog.index import HomeIndex
from command_corrector.catalog.models import Area, Entity, Home
from command_corrector.engine.core import Engine
from command_corrector.engine.decision import CheckKind, Outcome
from command_corrector.languages import load_pack
from command_corrector.user_config.models import UserConfig, UserSentence
from support import engine_for


def engine(
    *names: str, language: str = "es", triggers: tuple[str, ...] = (), **config: object
) -> Engine:
    entities = tuple(Entity(f"light.{n}", (name,)) for n, name in enumerate(names))
    home = Home(language, entities, triggers=triggers)
    settings = UserConfig(**config)  # type: ignore[arg-type]
    pack = load_pack(language).with_synonyms(settings.actions, settings.types)
    return Engine(HomeIndex(home, pack, settings), settings)


def test_example_of_the_design(es: Engine) -> None:
    decision = es.correct("ensiende la lus del belador porfa")
    assert decision.result == "enciende Velador"
    assert decision.outcome is Outcome.CORRECTED
    assert decision.check is not None
    assert decision.check.targets == {"light.velador"}
    assert {part.kind for part in decision.parts} == {"action", "name", "type"}


@pytest.mark.parametrize(
    "text",
    [
        "activa la oscilación del ventilador",
        "desactiva la oscilación del ventilador",
        "apaga la oscilasión del bentilador",
        "activa el modo silencioso del ventilador",
        "apaga el ventilador oscilante",
        "apaga el zumbador de las luces de la cosina",
    ],
)
def test_an_unknown_word_is_never_dropped_es(es: Engine, text: str) -> None:
    """It may be what was asked for: the fan would be turned off instead of its oscillation."""
    assert es.correct(text).result == text


@pytest.mark.parametrize(
    "text",
    [
        "turn off the exhaust fan oscillation",
        "turn off the oscillation of the exhaust fan",
        "turn on the quiet program of the exhaust fan",
    ],
)
def test_an_unknown_word_is_never_dropped_en(en: Engine, text: str) -> None:
    assert en.correct(text).result == text


def test_an_unknown_word_before_the_verb_can_be_dropped(es: Engine) -> None:
    decision = es.correct("chuta ensiende el belador")
    assert decision.result == "enciende Velador"
    assert [part.kind for part in decision.parts].count("extra") == 1


def test_the_score_is_the_weakest_part(es: Engine) -> None:
    decision = es.correct("ensiende el belador de letura")
    assert decision.score == min(part.score for part in decision.parts)


@pytest.mark.parametrize(
    "text",
    [
        "no apagues la lus del belador",
        "ya apagué la lus del belador",
        "recuérdame apagar el belador",
        "está encendido el belador",
        "apaga el belador cuando me duerma",
        "apaga el belador en una hora",
        "evita apagar el belador",
        "quién apagó el belador",
    ],
)
def test_guards_es(es: Engine, text: str) -> None:
    assert es.correct(text).outcome is Outcome.BLOCKED
    assert es.correct(text).result == text


@pytest.mark.parametrize(
    "text",
    [
        "don't turn off the desk lamb",
        "I turned off the desk lamb",
        "remind me to turn off the desk lamb",
        "is the desk lamb on",
        "turn off the desk lamb when I leave",
        "turn off the desk lamb in ten minutes",
        "who turned on the desk lamb",
    ],
)
def test_guards_en(en: Engine, text: str) -> None:
    assert en.correct(text).outcome is Outcome.BLOCKED
    assert en.correct(text).result == text


def test_an_infinitive_needs_a_request(es: Engine) -> None:
    assert es.correct("apagar el belador").outcome is Outcome.BLOCKED
    assert es.correct("puedes apagar el belador").result == "apaga Velador"


def test_on_and_off_are_never_guessed(en: Engine) -> None:
    assert en.correct("turn of the desk lamb").result == "turn of the desk lamb"
    assert en.correct("turn on the desk lamb off").result == "turn on the desk lamb off"
    assert en.correct("turn the desk lamb off").result == "turn off Desk lamp"


def test_two_similar_names_are_left_alone() -> None:
    decision = engine("Lámpara mesa", "Lámpara pesa").correct("apaga la lámpara tesa")
    assert decision.outcome is Outcome.AMBIGUOUS
    assert decision.result == decision.original


def test_a_word_that_exists_is_not_a_mistake(en: Engine) -> None:
    """ "bathroom" resembles "bedroom", but whoever says it does not mean the bedroom."""
    home = Home("en", (Entity("light.a", ("Lamp",), "b"),), (Area("b", ("Bedroom",)),))
    subject = Engine(HomeIndex(home, load_pack("en")))
    assert subject.correct("turn of the lights in the bathroom").result.endswith("bathroom")
    assert not subject.correct("switch off all lights inside bathroom").changed
    assert subject.correct("turn off the lights in the betroom").changed


def test_a_shared_alias_is_not_a_doubt() -> None:
    entities = (Entity("light.a", ("Farol",)), Entity("light.b", ("Farol",)))
    decision = Engine(HomeIndex(Home("es", entities), load_pack("es"))).correct("apaga el farrol")
    assert decision.result == "apaga Farol"
    assert decision.check is not None
    assert decision.check.targets == {"light.a", "light.b"}


def test_the_alias_that_was_said_is_the_one_written(es: Engine) -> None:
    assert es.correct("apaga la mákina de café").result == "apaga máquina de café"


def test_the_area_must_contain_the_entity() -> None:
    home = Home(
        "es",
        (Entity("light.a", ("Aplique",), "x"),),
        (Area("x", ("Cocina",)), Area("y", ("Comedor",))),
    )
    subject = Engine(HomeIndex(home, load_pack("es")))
    assert subject.correct("apaga el aplike de la cocina").result == "apaga Aplique de Cocina"
    assert not subject.correct("apaga el aplike del comedor").changed


def test_a_word_that_tells_things_apart_is_never_dropped(es: Engine) -> None:
    assert not es.correct("apaga el belador izquierdo").changed


def test_a_compound_order_is_left_alone(es: Engine) -> None:
    assert not es.correct("apaga el belador y ensiende la cafetera").changed


@pytest.mark.parametrize(
    "text", ["abre la serradura principal", "abre el porton del garage", "abre la rega"]
)
def test_sensitive_actions_need_permission(es: Engine, text: str) -> None:
    decision = es.correct(text)
    assert decision.outcome is Outcome.SENSITIVE
    assert decision.result == text
    assert engine_for("es", allow_sensitive=True).correct(text).changed


def test_closing_is_not_sensitive(es: Engine) -> None:
    assert es.correct("sierra el porton del garage").result == "cierra Portón del garaje"


def test_an_order_for_the_room_never_gets_a_destination(es: Engine) -> None:
    decision = es.correct("apaja la luz")
    assert decision.result == "apaga la luz"
    assert decision.check is not None
    assert decision.check.kind is CheckKind.ROOM


def test_sentences_of_automations_keep_their_meaning() -> None:
    subject = engine(triggers=("(hora|momento) de leer", "está lloviendo"))
    assert subject.correct("ora de ler").result == "hora de leer"
    assert not subject.correct("estoy leyendo").changed


def test_words_of_an_automation_are_not_thrown_away() -> None:
    """Half of a sentence that was badly heard must not become an order for something else."""
    entrance = Area("entrance", ("Entrada",))
    light = Entity("light.entrance", ("Techo",), "entrance")
    triggers = ("activa [la] entrada (consola|[nintendo] switch)",)
    home = Home("es", (light,), (entrance,), triggers=triggers)
    subject = Engine(HomeIndex(home, load_pack("es")))
    assert not subject.correct("activa la entrada nintendo suich").changed
    assert not subject.correct("activa la entrada apel tibi").changed
    assert not subject.correct("activa las luces de la entrada nintendo").changed
    assert subject.correct("activa la entrada consolla").result == "activa entrada consola"
    assert subject.correct("activa la enttrada").result == "enciende las luces de Entrada"


def test_what_is_already_right_in_an_automation_is_not_touched() -> None:
    kitchen = Area("kitchen", ("Cocina",))
    template = "(limpia|limpiar|olimpia) {areas}"
    home = Home("es", (), (kitchen,), triggers=(template,))
    subject = Engine(HomeIndex(home, load_pack("es")))
    assert not subject.correct_open_parts("limpia la cocina", template).changed
    assert subject.correct_open_parts("limpia la cosina", template).result == "limpia la Cocina"


def test_asking_for_an_automation_is_not_the_same_as_wishing_it() -> None:
    subject = engine(triggers=("a dormir", "barre {lugar}"))
    assert subject.correct("podrías barrer el patio").result == "barre el patio"
    assert not subject.correct("quiero dormir").changed
    assert not subject.correct("hay que barrer el patio").changed


def test_open_part_with_a_known_name(es: Engine) -> None:
    subject = Engine(
        HomeIndex(
            Home("es", areas=(Area("c", ("Cocina",)),), triggers=("limpia {area}",)),
            load_pack("es"),
        )
    )
    fixed = subject.correct_open_parts("limpia la cosina", "limpia {area}")
    assert fixed.result == "limpia la Cocina"
    assert not subject.correct_open_parts("limpia la cocina", "limpia {area}").changed
    assert not subject.correct_open_parts("limpia el establo", "limpia {area}").changed


def test_open_part_with_a_list_of_the_user() -> None:
    subject = engine(
        triggers=("alimenta al {mascota}", "agrega {producto} a la lista"),
        lists={"mascota": {"gato": "gato", "perro": "perro"}},
    )
    assert (
        subject.correct_open_parts("alimenta al jato", "alimenta al {mascota}").result
        == "alimenta al gato"
    )
    text = "agrega lechugga a la lista"
    assert not subject.correct_open_parts(text, "agrega {producto} a la lista").changed


def test_user_file() -> None:
    subject = engine(
        "Lámpara",
        replacements={"lampra": "lámpara"},
        actions={"turn_off": ("mata",)},
        aliases={"Lámpara": ("el sol",)},
        sentences=(UserSentence("hora del cuento"), UserSentence("modo pelis", "activa cine")),
        never_correct=("pregunta",),
    )
    assert subject.correct("mata la lampra").result == "apaga Lámpara"
    assert subject.correct("ensiende el zol").result == "enciende Lámpara"
    assert subject.correct("ora del cuento").result == "hora del cuento"
    assert subject.correct("modo peliz").result == "activa cine"
    assert subject.correct("pregunta ensiende la lampra").outcome is Outcome.BLOCKED


def test_replacements_only_touch_whole_words() -> None:
    subject = engine("Solana", replacements={"sol": "luna"})
    assert subject.correct("apaga la zolana").result == "apaga Solana"


def test_a_replacement_cannot_open_a_door() -> None:
    subject = engine(replacements={"sésamo": "abre la puerta"})
    assert subject.correct("sésamo").outcome is Outcome.SENSITIVE


@pytest.mark.parametrize("text", ["", "   ", "...", "🙂", "%", "a" * 5000, "apaga " * 300])
def test_strange_texts_pass_untouched(es: Engine, en: Engine, text: str) -> None:
    assert es.correct(text).result == text
    assert en.correct(text).result == text


def with_custom(*sentences: str) -> HomeIndex:
    """Return a home with sentences of the custom_sentences folder."""
    document = {"intents": {"Fiesta": {"data": [{"sentences": list(sentences)}]}}}
    home = Home("es", (Entity("light.velador", ("Velador",)),), (Area("c", ("Cocina",)),))
    return HomeIndex(home, load_pack("es"), custom=[document])


def test_custom_sentences_can_use_the_rules_of_home_assistant() -> None:
    index = with_custom("<enciende> el modo fiesta")
    assert index.warnings == []
    assert Engine(index).correct("ensiende el modo fiezta").result == "enciende el modo fiesta"


def test_custom_sentences_with_names_are_left_to_the_ordinary_commands() -> None:
    index = with_custom("<enciende> {name}", "<apaga> <luces> [de] {area}")
    assert index.warnings == []
    assert not index.open_sentences
    decision = Engine(index).correct("ensiende el belador")
    assert decision.result == "enciende Velador"
    assert decision.check is not None
    assert decision.check.kind is CheckKind.COMMAND


def test_a_rule_that_nobody_has_is_told() -> None:
    assert with_custom("<inventada> algo").warnings == [
        "custom sentence left out: the rule <inventada> does not exist"
    ]


def test_a_distant_sentence_does_not_hide_an_order_that_can_be_repaired() -> None:
    subject = Engine(with_custom("CH <apaga> todas las luces", "CH <apaga> [<todos>] <luces>"))
    assert subject.correct("apaga todas las lusez").result == "apaga todas las luces"

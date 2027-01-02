"""The connection with Home Assistant, against a simulated one."""

import asyncio
import json
import logging
import stat
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from accuracy import load_home
from command_corrector import grammar
from command_corrector.catalog.models import Entity, Home
from command_corrector.engine.decision import Outcome
from command_corrector.hass.cache import HomeCache
from command_corrector.hass.client import (
    READ_ONLY_COMMANDS,
    HassClient,
    NotAllowedError,
    TokenRejectedError,
    UnreachableError,
    parse_understanding,
)
from command_corrector.hass.monitor import HomeMonitor
from command_corrector.hass.snapshot import build_home, read_home
from command_corrector.logs import VERBOSE, Details
from command_corrector.service import CorrectionService
from command_corrector.settings import Mode, Settings
from fakes.hass import TOKEN, FakeHass


@pytest.fixture
async def hass() -> AsyncIterator[FakeHass]:
    fake = FakeHass(load_home("es"))
    await fake.start()
    yield fake
    await fake.stop()


async def until(condition: Callable[[], object], seconds: float = 5) -> None:
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.01)


def settings_for(tmp_path: Path, **changes: object) -> Settings:
    settings = Settings("tcp://stt:1", "ws://ha:1/api/websocket", TOKEN, data_dir=tmp_path)
    return replace(settings, **changes)  # type: ignore[arg-type]


# ------------------------------------------------------------------ client


async def test_only_read_commands_can_be_sent(hass: FakeHass) -> None:
    async with HassClient(hass.uri, TOKEN) as client:
        for command in (
            "call_service",
            "conversation/process",
            "assist_pipeline/run",
            "config/entity_registry/update",
            "execute_script",
            "fire_event",
        ):
            with pytest.raises(PermissionError):
                await client.ask(command)
    assert not hass.commands


def test_the_list_of_commands_is_closed() -> None:
    """Whoever adds a command has to come here and think about it."""
    assert {
        "auth/current_user",
        "config/area_registry/list",
        "config/device_registry/list",
        "config/entity_registry/get_entries",
        "config/floor_registry/list",
        "conversation/agent/homeassistant/debug",
        "conversation/chat_log/subscribe",
        "conversation/chat_log/subscribe_index",
        "conversation/sentences/list",
        "get_config",
        "get_states",
        "homeassistant/expose_entity/list",
        "subscribe_events",
    } == READ_ONLY_COMMANDS


async def test_wrong_token_and_no_server(hass: FakeHass) -> None:
    with pytest.raises(TokenRejectedError):
        async with HassClient(hass.uri, "wrong"):
            pass
    await hass.stop()
    with pytest.raises(UnreachableError):
        async with HassClient(hass.uri, TOKEN):
            pass


async def test_a_user_without_permission(hass: FakeHass) -> None:
    hass.admin = False
    async with HassClient(hass.uri, TOKEN) as client:
        with pytest.raises(NotAllowedError):
            await read_home(client)


async def test_a_lost_connection_does_not_leave_anyone_waiting(hass: FakeHass) -> None:
    hass.delay = 30
    async with HassClient(hass.uri, TOKEN) as client:
        question = asyncio.create_task(client.interpret(["hola"], "es"))
        await until(lambda: hass.commands)
        await hass.drop_everyone()
        with pytest.raises(UnreachableError):
            await question


def test_an_incomplete_match_is_not_understood() -> None:
    assert parse_understanding(None) is None
    assert parse_understanding({"match": False, "source": "builtin"}) is None
    assert parse_understanding({"match": True, "source": "something new"}) is None


# ------------------------------------------------------------------ picture of the home


async def test_the_home_is_read_as_it_is(hass: FakeHass) -> None:
    async with HassClient(hass.uri, TOKEN) as client:
        assert await read_home(client) == load_home("es")


def test_names_and_areas_follow_the_rules_of_home_assistant() -> None:
    def entry(**changes: object) -> dict[str, object]:
        return {"aliases": [None], "area_id": None, "device_id": None, **changes}

    home = build_home(
        language="en",
        exposed=["light.full", "light.none", "light.only", "light.yaml", "light.gone", "light.off"],
        entries={
            "light.full": entry(aliases=[None, " Reading  light "], device_id="child"),
            "light.none": entry(aliases=[]),
            "light.only": entry(aliases=["Sun"], area_id="own", device_id="child"),
            "light.yaml": None,
            "light.gone": entry(),
            "light.off": entry(disabled_by="user"),
        },
        states=[
            {"entity_id": f"light.{name}", "attributes": {"friendly_name": f"Desk {name}"}}
            for name in ("full", "none", "only", "yaml", "off")
        ],
        devices=[
            {"id": "child", "area_id": None, "parent_device_id": "parent"},
            {"id": "parent", "area_id": "study"},
        ],
        areas=[{"area_id": "study", "name": "Study", "aliases": ["office"], "floor_id": None}],
        floors=[],
        triggers=["a", "a", "b"],
    )
    assert home.entities == (
        Entity("light.full", ("Desk full", "Reading light"), "study"),
        Entity("light.none", ()),
        Entity("light.only", ("Sun",), "own"),
        Entity("light.yaml", ("Desk yaml",)),
    )
    assert home.areas[0].names == ("Study", "office")
    assert home.triggers == ("a", "b")


async def test_only_names_of_exposed_entities_go_to_the_speech_to_text(
    hass: FakeHass, tmp_path: Path
) -> None:
    hidden = {"entity_id": "light.hidden", "aliases": [None, "Secret alias"], "area_id": None}
    hass.answers["config/entity_registry/get_entries"]["light.hidden"] = hidden
    hass.answers["get_states"].append(
        {
            "entity_id": "light.hidden",
            "state": "off",
            "attributes": {"friendly_name": "Secret name"},
        }
    )
    async with HassClient(hass.uri, TOKEN) as client:
        home = await read_home(client)

    async def vocabulary(**changes: object) -> tuple[list[str], list[str]]:
        subject = CorrectionService(settings_for(tmp_path, **changes))
        await subject.use(home)
        return subject.vocabulary_for_stt()

    names, phrases = await vocabulary(send_names_to_stt=True, phrases=("Buenas Noches", "mine"))
    assert {"Cafetera", "máquina de café"} <= set(names), "the name and its aliases"
    assert {"Sala", "living", "Primer piso", "planta baja"} <= set(names), "areas and floors too"
    assert not {"Secret name", "Secret alias"} & set(names)
    assert len(names) == len(set(names))
    assert phrases[:2] == ["Buenas Noches", "mine"], "the ones of the user go first"
    assert "buenas noches" not in phrases, "and are not repeated"
    assert {"apaga todo", "limpia", "a la despensa"} <= set(phrases)
    assert (await vocabulary(send_names_to_stt=True, max_stt_names=3))[0] == names[:3]
    assert await vocabulary() == ([], []), "nothing leaves the home by default"
    assert await vocabulary(phrases=("mine",)) == ([], ["mine"])


def test_the_cache_is_private(tmp_path: Path) -> None:
    cache = HomeCache(tmp_path)
    assert cache.load() is None
    home = load_home("es")
    cache.save(home)
    path = tmp_path / "cache" / "home.json"
    assert cache.load() == home
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    path.write_text(json.dumps({"language": 3}))
    assert cache.load() is None


# ------------------------------------------------------------------ monitor


class Watcher:
    def __init__(self, uri: str, token: str = TOKEN, **options: Any) -> None:
        self.homes: list[Home] = []
        options = {"quiet_seconds": 0.05, "longest_wait": 0.1, **options}
        self.monitor = HomeMonitor(lambda: HassClient(uri, token), self._keep, **options)

    async def _keep(self, home: Home) -> None:
        self.homes.append(home)

    async def __aenter__(self) -> Watcher:
        self.task = asyncio.create_task(self.monitor.run())
        return self

    async def __aexit__(self, *_: object) -> None:
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)


async def test_changes_are_read_once_when_they_come_together(hass: FakeHass) -> None:
    async with Watcher(hass.uri) as watcher:
        await until(lambda: watcher.homes)
        reads = hass.commands["get_states"]
        hass.use(replace(hass.home, triggers=("frase nueva",)))
        for _ in range(10):
            await hass.fire("entity_registry_updated")
            await hass.fire("automation_reloaded")
        await until(lambda: len(watcher.homes) == 2)
        assert watcher.homes[-1].triggers == ("frase nueva",)
        assert hass.commands["get_states"] == reads + 1


async def test_a_full_read_finds_changes_without_an_event(hass: FakeHass) -> None:
    async with Watcher(hass.uri, full_read_seconds=0.05) as watcher:
        await until(lambda: watcher.homes)
        hass.use(replace(hass.home, triggers=()))
        await until(lambda: len(watcher.homes) == 2)


async def test_it_waits_until_home_assistant_has_started(hass: FakeHass) -> None:
    hass.state = "STARTING"
    async with Watcher(hass.uri) as watcher:
        await until(lambda: hass.commands["get_config"])
        await asyncio.sleep(0.1)
        assert not watcher.homes
        hass.state = "RUNNING"
        await until(lambda: watcher.homes)


async def test_it_connects_again(hass: FakeHass) -> None:
    async with Watcher(hass.uri, longest_wait=0.05) as watcher:
        watcher.monitor._longest_wait = 0.05
        await until(lambda: watcher.homes)
        await hass.stop()
        await until(lambda: not watcher.monitor.connected)
        assert await watcher.monitor.interpret(["hola"], "es") is None
        await hass.start()
        await until(lambda: watcher.monitor.connected)


async def test_a_rejected_token_is_not_tried_again(
    hass: FakeHass, caplog: pytest.LogCaptureFixture
) -> None:
    async with Watcher(hass.uri, token="wrong") as watcher:
        await until(watcher.task.done)
    assert hass.connections == 1
    assert "rejected the token" in caplog.text
    assert "wrong" not in caplog.text


# ------------------------------------------------------------------ the whole correction


@pytest.fixture
async def service(hass: FakeHass, tmp_path: Path) -> AsyncIterator[CorrectionService]:
    subject = CorrectionService(settings_for(tmp_path, max_delay_ms=1000))
    await subject.start()
    monitor = HomeMonitor(lambda: HassClient(hass.uri, TOKEN), subject.update_home)
    subject.interpreter = monitor
    task = asyncio.create_task(monitor.run())
    await until(lambda: monitor.connected and subject._ready)
    yield subject
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_a_confirmed_correction(service: CorrectionService, hass: FakeHass) -> None:
    decision = await service.decide("ensiende la lus del belador porfa", "es-CL")
    assert decision.result == "enciende Velador"
    assert decision.confirmed_by == "Home Assistant"
    assert hass.commands["conversation/agent/homeassistant/debug"] == 1


async def test_nothing_is_asked_when_there_is_nothing_to_correct(
    service: CorrectionService, hass: FakeHass
) -> None:
    for text in ("enciende Velador", "gracias", "apaga la luz", "no apagues el belador"):
        assert await service.correct(text, "es") == text
    assert not hass.commands["conversation/agent/homeassistant/debug"]


async def test_what_home_assistant_understands_is_left_alone(
    service: CorrectionService, hass: FakeHass
) -> None:
    """A sentence that is newer than our picture of the home."""
    hass.use(replace(hass.home, triggers=("ensiende el belador",)))
    decision = await service.decide("ensiende el belador", "es")
    assert decision.outcome is Outcome.UNDERSTOOD
    assert not decision.changed


async def test_a_wrong_target_is_not_confirmed(service: CorrectionService, hass: FakeHass) -> None:
    hass.use(Home("es", (Entity("light.other", ("Velador",)),)))
    decision = await service.decide("ensiende el belador", "es")
    assert decision.outcome is Outcome.UNCONFIRMED
    assert decision.result == "ensiende el belador"


async def test_a_slow_answer_lets_the_original_through(hass: FakeHass, tmp_path: Path) -> None:
    subject = CorrectionService(settings_for(tmp_path, max_delay_ms=100))
    await subject.update_home(hass.home)
    async with Watcher(hass.uri) as watcher:
        await until(lambda: watcher.monitor.connected)
        subject.interpreter = watcher.monitor
        hass.delay = 5
        start = asyncio.get_running_loop().time()
        assert await subject.correct("ensiende el belador", "es") == "ensiende el belador"
        assert asyncio.get_running_loop().time() - start < 0.5


async def test_without_home_assistant_only_what_is_almost_certain(tmp_path: Path) -> None:
    HomeCache(tmp_path).save(load_home("es"))
    subject = CorrectionService(settings_for(tmp_path))
    await subject.start()
    sure = await subject.decide("ensiende el belador", "es")
    assert sure.result == "enciende Velador"
    assert sure.confirmed_by == "the local grammar"
    doubtful = await subject.decide("apaga la caferera", "es")
    assert doubtful.outcome is Outcome.UNCONFIRMED


async def test_open_parts_of_automations(service: CorrectionService, hass: FakeHass) -> None:
    hass.use(replace(hass.home, triggers=("limpia {area}", "anota {cosa}")))
    await service.update_home(hass.home)
    assert await service.correct("limpia la cosina", "es") == "limpia la Cocina"
    assert await service.correct("anota pam", "es") == "anota pam"


async def test_modes_languages_and_no_home(
    hass: FakeHass, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    text = "ensiende el belador"
    empty = CorrectionService(settings_for(tmp_path))
    await empty.start()
    assert await empty.correct(text, "es") == text

    observing = CorrectionService(settings_for(tmp_path, mode=Mode.OBSERVE))
    await observing.update_home(hass.home)
    assert await observing.correct(text, "es") == text
    assert "It would be corrected" in caplog.text
    assert "belador" not in caplog.text

    off = CorrectionService(settings_for(tmp_path, mode=Mode.OFF))
    await off.update_home(hass.home)
    assert await off.correct(text, "es") == text

    normal = CorrectionService(settings_for(tmp_path))
    await normal.update_home(hass.home)
    assert await normal.correct(text, "fr") == text
    assert await normal.correct(text, None) == "enciende Velador"
    assert "belador" not in caplog.text


async def test_the_log_tells_what_came_in_each_step_and_what_went_out(
    hass: FakeHass, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(VERBOSE)

    async def told(
        text: str, stt_seconds: float | None = 0.25, **changes: object
    ) -> tuple[str, dict[str, Any]]:
        subject = CorrectionService(settings_for(tmp_path, **changes))
        async with HassClient(hass.uri, TOKEN) as client:
            subject.interpreter = client
            await subject.use(hass.home)
            caplog.clear()
            await subject.correct(text, "es", stt_seconds)
        assert len(caplog.records) == 1, "one message, so two sentences do not get mixed"
        details: Details = caplog.records[0].details  # type: ignore[attr-defined]
        assert not text or text not in repr(details.facts) + caplog.messages[0]
        return "\n".join(details.lines), {**details.facts, **details.private}

    text, data = await told("ensiende la lus del belador")
    assert "in:  'ensiende la lus del belador' (language: es)" in text
    assert "grammar: does not understand it" in text
    assert "name: 'belador' -> 'Velador' (99%)" in text
    assert "'enciende Velador': HassTurnOn, for light.velador" in text
    assert text.endswith("out: 'enciende Velador'")
    assert (data["heard"], data["sent"]) == ("ensiende la lus del belador", "enciende Velador")
    assert data["understood_locally"] is data["changed"] is True
    assert (data["stt_ms"], data["stt_early"]) == (250, False)
    assert "before the audio ended" not in text
    assert data["steps"][-1]["at_ms"] <= data["took_ms"]
    assert data["parts"][1]["matched"] == "Velador"

    text, data = await told("enciende el velador", None)
    assert "the speech-to-text answered before the audio ended" in text
    assert (data["stt_ms"], data["stt_early"]) == (None, True)
    assert "grammar: HassTurnOn, for light.velador" in text
    assert data["understood_locally"] is True
    assert data["changed"] is False

    assert "because of 'no'" in (await told("no apagues el belador"))[0]
    assert "before the action there is 'mi'" in (await told("mi hermano apaga el belador"))[0]
    text, data = await told("cuéntame un chiste")
    assert "action: none was found" in text
    assert text.endswith("out: 'cuéntame un chiste' (unchanged)")
    assert data["understood_locally"] is False
    assert (await told(""))[1]["reason"] == "the speech-to-text heard nothing"

    _, data = await told("ensiende el belador", mode=Mode.OBSERVE)
    assert (data["proposed"], data["sent"]) == ("enciende Velador", "ensiende el belador")
    assert data["understood_locally"] is False
    _, data = await told("ensiende el belador", mode=Mode.OFF)
    assert data["reason"] == "MODE is off"
    assert data["understood_locally"] is None


async def test_an_internal_error_lets_the_original_through(
    hass: FakeHass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subject = CorrectionService(settings_for(tmp_path))
    await subject.update_home(hass.home)

    def fail(*_: object) -> None:
        raise RuntimeError

    monkeypatch.setattr("command_corrector.engine.core.Engine.correct", fail)
    assert await subject.correct("ensiende el belador", "es") == "ensiende el belador"


async def test_the_first_sentence_finds_everything_prepared(
    hass: FakeHass, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grammar._official_intents.cache_clear()
    subject = CorrectionService(settings_for(tmp_path))
    await subject.use(hass.home)

    def late(*_: object, **__: object) -> None:
        raise AssertionError("the grammar was still being prepared")

    monkeypatch.setattr("hassil.intents.parse_sentence", late)
    for text, language in (("enciende el velador", "es"), ("turn on the lights", "en")):
        assert (await subject.decide(text, language)).outcome is Outcome.UNDERSTOOD


async def test_the_user_file_is_applied_when_it_is_saved(hass: FakeHass, tmp_path: Path) -> None:
    subject = CorrectionService(settings_for(tmp_path))
    await subject.start()
    await subject.update_home(hass.home)
    task = asyncio.create_task(subject.watch_files(every=0.01))
    text = "mata el velador"
    assert await subject.correct(text, "es") == text
    (tmp_path / "es.yaml").write_text('synonyms:\n  apagar: ["mata"]\n')
    async with asyncio.timeout(5):
        while await subject.correct(text, "es") == text:
            await asyncio.sleep(0.02)
    assert await subject.correct(text, "es") == "apaga Velador"
    task.cancel()


async def test_custom_sentences(hass: FakeHass, tmp_path: Path) -> None:
    folder = tmp_path / "custom" / "es"
    folder.mkdir(parents=True)
    (folder / "siesta.yaml").write_text(
        "language: es\n"
        "intents:\n"
        "  Siesta:\n"
        "    data:\n"
        "      - sentences: ['(hora|momento) de la siesta']\n"
    )
    (folder / "broken.yaml").write_text("intents: [")
    subject = CorrectionService(settings_for(tmp_path, hass_sentences_dir=tmp_path / "custom"))
    await subject.update_home(hass.home)
    assert await subject.correct("ora de la ciesta", "es") == "hora de la siesta"
    assert await subject.correct("ensiende el belador", "es") == "enciende Velador"

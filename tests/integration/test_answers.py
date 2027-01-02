"""The log of what a language model answers, and that it never gets in the way of a sentence."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from accuracy import load_home
from command_corrector.hass.answers import AnswerLog
from command_corrector.hass.client import HassClient
from command_corrector.hass.monitor import HomeMonitor
from command_corrector.logs import LLM_EVENT, Details
from command_corrector.service import CorrectionService
from command_corrector.settings import Settings
from fakes.hass import TOKEN, FakeHass

MODEL = "conversation.some_model"
JOKE = {"agent_id": MODEL, "content": "Había una vez"}
DONE = {"agent_id": "conversation.home_assistant", "content": "Listo"}


class House:
    """A corrector that is connected, and what it has written down."""

    def __init__(self, hass: FakeHass, folder: Path, log: pytest.LogCaptureFixture) -> None:
        self.hass = hass
        self._log = log
        self.service = CorrectionService(
            Settings("", "", TOKEN, languages=("es",), data_dir=folder)
        )
        self.service.answers = AnswerLog()
        self.monitor = HomeMonitor(
            lambda: HassClient(hass.uri, TOKEN),
            self.service.update_home,
            answers=self.service.answers,
            longest_wait=0.1,
        )

    async def say(self, text: str, conversation: str, *answers: dict[str, Any]) -> None:
        await self.hass.chat(conversation, await self.service.correct(text, "es"), *answers)
        await asyncio.sleep(0.05)

    @property
    def written(self) -> list[dict[str, Any]]:
        found: list[Details] = [r.details for r in self._log.records if hasattr(r, "details")]
        return [{**d.facts, **d.private} for d in found if d.facts["event"] == LLM_EVENT]


async def until(condition: Callable[[], object]) -> None:
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


@pytest.fixture
async def house(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> AsyncIterator[House]:
    caplog.set_level("INFO")
    hass = FakeHass(load_home("es"))
    await hass.start()
    subject = House(hass, tmp_path, caplog)
    task = asyncio.create_task(subject.monitor.run())
    await until(lambda: "The home was read" in caplog.text)
    yield subject
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await hass.stop()


async def test_what_the_model_answers_is_written_with_what_was_known(house: House) -> None:
    await house.say("cuéntame un chiste", "a", JOKE)
    (entry,) = house.written
    assert (entry["heard"], entry["sent"]) == ("cuéntame un chiste", "cuéntame un chiste")
    assert entry["reason"] == "nothing in the home is close enough"
    assert (entry["answered_by"], entry["answer"]) == (MODEL, "Había una vez")
    assert entry["answer_ms"] >= 0
    assert entry["actions"] == []
    assert json.dumps(entry, default=str)


async def test_what_the_model_did(house: House) -> None:
    call = {"id": "1", "tool_name": "HassTurnOn", "tool_args": {"name": "Velador"}}
    using = {"agent_id": MODEL, "tool_calls": [call]}
    await house.say("hágase la luz en mi mesita", "a", using, {"agent_id": MODEL, "content": "Ya"})
    (entry,) = house.written
    assert entry["actions"] == [{"name": "HassTurnOn", "args": {"name": "Velador"}}]
    assert entry["answer"] == "Ya"


async def test_what_is_solved_locally_is_not_written(house: House) -> None:
    # Home Assistant says that the model used the tool, although it only takes note of it.
    using = {"agent_id": MODEL, "tool_calls": [{"tool_name": "HassTurnOn", "tool_args": {}}]}
    await house.say("ensiende el belador", "a", using, DONE)
    await house.say("hora de dormir", "b", {"agent_id": "sentence_trigger", "content": ""})
    assert house.written == []


async def test_a_question_that_was_understood_but_the_model_answered(house: House) -> None:
    """This is what the corrector alone cannot know."""
    await house.say("enciende el velador", "a", JOKE)
    (entry,) = house.written
    assert entry["understood_locally"] is True


async def test_every_sentence_of_a_conversation_counts(house: House) -> None:
    await house.say("cuéntame un chiste", "a", JOKE)
    await house.say("enciende el velador", "a", DONE)
    await house.say("otro más", "a", JOKE)
    await house.hass.forget_chat("a")
    await house.say("cuéntame un chiste", "b", JOKE)
    assert [e["heard"] for e in house.written] == [
        "cuéntame un chiste",
        "otro más",
        "cuéntame un chiste",
    ]


async def test_what_was_not_said_through_here_is_not_even_listened_to(house: House) -> None:
    await house.hass.chat("a", "lo escribí en el teléfono", JOKE)
    await asyncio.sleep(0.05)
    assert house.written == []
    assert house.hass.commands["conversation/chat_log/subscribe"] == 0


async def test_it_listens_again_after_losing_the_connection(house: House) -> None:
    await house.hass.drop_everyone()
    await until(lambda: house.hass.connections == 2 and house.monitor.connected)
    await house.say("cuéntame un chiste", "a", JOKE)
    assert [e["answered_by"] for e in house.written] == [MODEL]


async def test_without_home_assistant_it_is_a_guess(house: House) -> None:
    await house.hass.stop()
    await until(lambda: not house.monitor.connected)
    await house.service.correct("cuéntame un chiste", "es")
    await house.service.correct("enciende el velador", "es")
    (entry,) = house.written
    assert (entry["heard"], entry["answered_by"]) == ("cuéntame un chiste", None)


async def test_an_older_home_assistant(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO")
    hass = FakeHass(load_home("es"))
    hass.tells_who_answers = False
    await hass.start()
    house = House(hass, tmp_path, caplog)
    task = asyncio.create_task(house.monitor.run())
    await until(lambda: "The home was read" in caplog.text)
    assert "does not tell who answers" in caplog.text
    assert await house.service.correct("ensiende el belador", "es") == "enciende Velador"
    await house.service.correct("cuéntame un chiste", "es")
    assert [e["answered_by"] for e in house.written] == [None]
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await hass.stop()


@pytest.mark.parametrize("broken", ["expect", "hear"])
async def test_if_it_breaks_the_sentences_go_on(
    house: House, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("broken")

    where = "AnswerLog.expect" if broken == "expect" else "_Conversation.hear"
    monkeypatch.setattr(f"command_corrector.hass.answers.{where}", fail)
    await house.say("cuéntame un chiste", "a", JOKE)
    assert await house.service.correct("ensiende el belador", "es") == "enciende Velador"
    assert house.hass.connections == 1, "the connection is still the same one"


async def test_nobody_waits_for_the_answer(house: House) -> None:
    """A model that never ends, or says nothing, does not hold anything."""
    await house.say("cuéntame un chiste", "a")
    start = time.perf_counter()
    for _ in range(100):
        await house.service.correct("cuéntame un chiste", "es")
    assert time.perf_counter() - start < 5
    assert house.written == []

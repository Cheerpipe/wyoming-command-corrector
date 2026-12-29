"""The program as it runs in the container, with everything around it simulated."""

import asyncio
import json
import os
import signal
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStop
from wyoming.client import AsyncTcpClient

from accuracy import load_home
from command_corrector.logs import LOG_FILE
from fakes.hass import TOKEN, FakeHass
from fakes.stt import FakeStt

PORT = 10399


class World:
    def __init__(self, folder: Path, hass: FakeHass, stt: FakeStt) -> None:
        self.hass, self.stt = hass, stt
        token = folder / "token"
        token.write_text(TOKEN)
        self.environment = {
            "PATH": os.environ["PATH"],
            "HASS_URI": f"http://127.0.0.1:{hass.port}",
            "HASS_TOKEN_FILE": str(token),
            "STT_URI": stt.uri,
            "URI": f"tcp://127.0.0.1:{PORT}",
            "DATA_DIR": str(folder / "data"),
        }
        (folder / "data").mkdir()

    async def start(self, *arguments: str, **changes: str) -> asyncio.subprocess.Process:
        return await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "command_corrector",
            *arguments,
            env=self.environment | changes,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

    async def finish(self, *arguments: str, **changes: str) -> tuple[int, str]:
        process = await self.start(*arguments, **changes)
        async with asyncio.timeout(20):
            output, _ = await process.communicate()
        assert process.returncode is not None
        return process.returncode, output.decode()


@pytest.fixture
async def world(tmp_path: Path) -> AsyncIterator[World]:
    hass, stt = FakeHass(load_home("es")), FakeStt("ensiende la lus del belador porfa")
    await hass.start()
    await stt.start()
    yield World(tmp_path, hass, stt)
    await hass.stop()
    await stt.stop()


async def say_something() -> str:
    async with AsyncTcpClient("127.0.0.1", PORT) as client:
        await client.write_event(Transcribe(language="es").event())
        await client.write_event(AudioChunk(16000, 2, 1, b"1234").event())
        await client.write_event(AudioStop().event())
        event = await client.read_event()
        assert event is not None
        return Transcript.from_event(event).text


async def wait_for(process: asyncio.subprocess.Process, text: str) -> str:
    assert process.stdout is not None
    seen = ""
    async with asyncio.timeout(20):
        while text not in seen:
            line = await process.stdout.readline()
            assert line, seen
            seen += line.decode()
    return seen


async def test_from_voice_to_corrected_text(world: World) -> None:
    process = await world.start("run")
    log = await wait_for(process, "The home was read")
    assert await say_something() == "enciende Velador"
    assert (await world.finish("health"))[0] == 0
    process.send_signal(signal.SIGTERM)
    async with asyncio.timeout(8):
        rest, _ = await process.communicate()
    log += rest.decode()
    assert process.returncode == 0
    assert "Corrected: approximate match" in log
    assert "belador" not in log
    assert TOKEN not in log
    data = Path(world.environment["DATA_DIR"])
    assert sorted(path.name for path in data.iterdir()) == ["cache", "en.yaml", "es.yaml"]


async def test_the_log_file_is_complete_when_it_stops(world: World) -> None:
    process = await world.start("run", LOG_FILE_LEVEL="verbose")
    log = await wait_for(process, "The home was read")
    await say_something()
    process.send_signal(signal.SIGTERM)
    async with asyncio.timeout(8):
        log += (await process.communicate())[0].decode()
    assert "LOG_FILE_LEVEL is verbose" in log
    assert "belador" not in log
    text = (Path(world.environment["DATA_DIR"]) / LOG_FILE).read_text()
    assert TOKEN not in text
    entries = [json.loads(line) for line in text.splitlines()]
    assert entries[0]["event"] == "start"
    sentence = next(entry for entry in entries if entry.get("event") == "sentence")
    assert sentence["sent"] == "enciende Velador"
    assert sentence["stt_ms"] is not None
    assert entries[-1]["message"] == "Stopping"


async def test_it_transcribes_without_home_assistant(world: World) -> None:
    await world.hass.stop()
    process = await world.start()
    await wait_for(process, "Home Assistant is not available")
    assert await say_something() == "ensiende la lus del belador porfa"
    process.send_signal(signal.SIGTERM)
    async with asyncio.timeout(8):
        assert await process.wait() == 0
        await process.communicate()


async def test_what_is_missing_is_explained(world: World) -> None:
    code, output = await world.finish(STT_URI="", MODE="maybe")
    assert code == 2
    assert "STT_URI is missing" in output
    assert "MODE should be" in output


async def test_check(world: World) -> None:
    code, output = await world.finish("check")
    assert code == 0
    assert "Fake STT" in output
    assert "entities exposed" in output
    assert await world.finish("check", "hass", "--language", STT_URI="") == (0, "es\n")
    assert (await world.finish("check", "stt", HASS_URI="", HASS_TOKEN_FILE=""))[0] == 0

    # The address can be tried before having a token, and without a failed login.
    assert (await world.finish("check", "address", STT_URI="", HASS_TOKEN_FILE=""))[0] == 0
    assert world.hass.rejected == 0

    assert (await world.finish("check", STT_URI="127.0.0.1:9"))[0] == 20
    assert (await world.finish("check", HASS_URI="127.0.0.1:9"))[0] == 10
    code, output = await world.finish("check", HASS_TOKEN_FILE="", HASS_TOKEN="wrong-token")
    assert code == 11
    assert "wrong-token" not in output
    world.hass.admin = False
    assert (await world.finish("check"))[0] == 12


async def test_explain(world: World) -> None:
    code, output = await world.finish("explain", "ensiende la lus del belador")
    assert code == 0
    assert "enciende Velador" in output
    assert "name: belador -> Velador" in output
    assert "HassTurnOn, for light.velador" in output
    _, output = await world.finish("explain", "no apagues el belador", "--language", "es")
    assert "No changes" in output


async def test_health_without_a_proxy(world: World) -> None:
    assert (await world.finish("health"))[0] == 1

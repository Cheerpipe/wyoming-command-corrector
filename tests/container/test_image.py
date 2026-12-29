"""The image, running for real between a simulated speech-to-text and a simulated home.

Build it first: docker build -t wyoming-command-corrector:test .
"""

import asyncio
import json
import os
import subprocess
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioStop
from wyoming.client import AsyncTcpClient

from accuracy import load_home
from command_corrector.logs import LOG_FILE
from fakes.hass import TOKEN, FakeHass
from fakes.stt import FakeStt

pytestmark = pytest.mark.container
IMAGE = os.environ.get("IMAGE", "wyoming-command-corrector:test")
SAID = "ensiende la lus del belador porfa"


def docker(*arguments: str, check: bool = True) -> str:
    result = subprocess.run(
        ["docker", *arguments], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0 or not check, result.stderr
    return result.stdout + result.stderr


class Container:
    """A disposable container. Only the ones created here are ever removed."""

    def __init__(self, folder: Path, hass_port: int, stt_port: int) -> None:
        self.name = f"command-corrector-test-{uuid.uuid4().hex[:8]}"
        self.data = folder / "data"
        self.data.mkdir()
        self.token = folder / "hass_token"
        self.token.write_text(TOKEN)
        self.token.chmod(0o600)
        self.environment = {
            "HASS_URI": f"http://host.docker.internal:{hass_port}",
            "STT_URI": f"tcp://host.docker.internal:{stt_port}",
            "HASS_TOKEN_FILE": "/run/secrets/hass_token",
        }

    def start(self, *options: str, data: str = "rw", **changes: str) -> None:
        variables = [f"--env={k}={v}" for k, v in (self.environment | changes).items()]
        docker(
            "run",
            "--detach",
            f"--name={self.name}",
            "--publish=127.0.0.1::10310",
            "--add-host=host.docker.internal:host-gateway",
            "--security-opt=no-new-privileges:true",
            f"--volume={self.data}:/data:{data}",
            f"--volume={self.token}:/run/secrets/hass_token:ro",
            *variables,
            *options,
            IMAGE,
        )

    @property
    def logs(self) -> str:
        return docker("logs", self.name)

    def state(self) -> dict[str, object]:
        state: dict[str, object] = json.loads(
            docker("inspect", self.name, "--format={{json .State}}")
        )
        return state

    async def run(self, *arguments: str) -> str:
        """Run something inside while the simulated servers keep answering."""
        return await asyncio.to_thread(docker, "exec", self.name, *arguments)

    async def until_logged(self, text: str) -> None:
        async with asyncio.timeout(40):
            while text not in self.logs:
                assert self.state()["Running"], self.logs
                await asyncio.sleep(0.2)

    async def until_stopped(self) -> int:
        async with asyncio.timeout(60):
            while self.state()["Running"]:
                await asyncio.sleep(0.2)
        return int(str(self.state()["ExitCode"]))

    async def say(self) -> str:
        port = int(docker("port", self.name, "10310/tcp").split(":")[-1])
        async with asyncio.timeout(10), AsyncTcpClient("127.0.0.1", port) as client:
            await client.write_event(Transcribe(language="es").event())
            await client.write_event(AudioStop().event())
            event = await client.read_event()
            assert event is not None
            return Transcript.from_event(event).text


@pytest.fixture
async def container(tmp_path: Path) -> AsyncIterator[Container]:
    hass, stt = FakeHass(load_home("es")), FakeStt(SAID)
    await hass.start("0.0.0.0")
    await stt.start("0.0.0.0")
    subject = Container(tmp_path, hass.port, int(stt.uri.rpartition(":")[2]))
    yield subject
    docker("rm", "--force", "--volumes", subject.name, check=False)
    await hass.stop()
    await stt.stop()


async def test_from_voice_to_corrected_text(container: Container) -> None:
    container.start()
    await container.until_logged("The home was read")
    assert await container.say() == "enciende Velador"

    processes = await container.run("sh", "-c", PROCESSES)
    owners = [line.split()[0] for line in processes.splitlines() if "command-corrector run" in line]
    assert owners, processes
    assert "0" not in owners, processes

    assert {path.name for path in container.data.iterdir()} == {"cache", "en.yaml", "es.yaml"}
    explained = await container.run("command-corrector", "explain", SAID)
    assert "enciende Velador" in explained

    async with asyncio.timeout(20):
        while container.state()["Health"]["Status"] != "healthy":  # type: ignore[index]
            await asyncio.sleep(0.5)

    start = time.monotonic()
    docker("stop", container.name)
    assert time.monotonic() - start < 10
    assert container.state()["ExitCode"] == 0, container.logs
    assert TOKEN not in container.logs
    assert TOKEN not in docker("inspect", container.name)
    assert "belador" not in container.logs


PROCESSES = """
for folder in /proc/[0-9]*; do
  echo "$(stat -c %u $folder) $(tr '\\0' ' ' < $folder/cmdline)"
done 2>/dev/null
"""


async def test_read_only_everywhere(container: Container) -> None:
    container.start(
        "--read-only",
        "--tmpfs=/run:exec",
        "--tmpfs=/tmp",
        "--env=S6_READ_ONLY_ROOT=1",
        data="ro",
        LOG_FILE_LEVEL="verbose",
    )
    await container.until_logged("The home was read")
    assert "The log file cannot be created" in container.logs
    assert await container.say() == "enciende Velador"


async def test_the_log_stays_in_the_data_folder(container: Container) -> None:
    container.start(LOG_FILE_LEVEL="verbose")
    await container.until_logged("The home was read")
    await container.say()
    docker("stop", container.name)
    text = (container.data / LOG_FILE).read_text()
    assert '"sent": "enciende Velador"' in text
    assert TOKEN not in text


async def test_without_home_assistant(container: Container) -> None:
    container.start(HASS_URI="http://host.docker.internal:9")
    await container.until_logged("Home Assistant is not available")
    assert await container.say() == SAID
    assert await container.run("command-corrector", "health") == ""


async def test_a_missing_setting_stops_it_and_says_which(container: Container) -> None:
    container.start(STT_URI="")
    assert await container.until_stopped() == 2
    assert "STT_URI is missing" in container.logs


async def test_it_gives_up_after_five_failures(container: Container) -> None:
    container.start(URI="tcp://192.168.1.254:10310")  # an address the container does not have
    assert await container.until_stopped() == 1
    assert "failed 5 times" in container.logs

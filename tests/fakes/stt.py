"""A speech-to-text that always hears what it is told to hear.

It can also run alone: uv run python -m fakes.stt "ensiende la lus del belador" 10300
"""

import asyncio
import json
import sys
from collections.abc import Awaitable, Callable
from typing import Any

from command_corrector.wyoming.framing import RawEvent, make_event, read_event, write_event

INFO: dict[str, Any] = {
    "asr": [
        {
            "name": "Fake STT",
            "attribution": {"name": "nobody", "url": "https://example.org"},
            "installed": True,
            "description": "It hears what it is told",
            "version": "1.0",
            "models": [
                {
                    "name": "fake",
                    "attribution": {"name": "nobody", "url": "https://example.org"},
                    "installed": True,
                    "description": None,
                    "version": "1.0",
                    "languages": ["es", "en"],
                }
            ],
            "supports_transcript_streaming": False,
            "requires_external_vad": True,
            "prefers_auto_gain_enabled": False,
            "something_from_the_future": {"kept": True},
        }
    ],
    "tts": [],
    "from_the_future": 1,
}
type Script = Callable[[FakeStt, RawEvent, asyncio.StreamWriter], Awaitable[bool]]


class FakeStt:
    """Records everything it receives. A `script` can replace its behavior: False hangs up."""

    def __init__(self, text: str = "", script: Script | None = None) -> None:
        self.text = text
        self.script = script
        self.received: list[RawEvent] = []
        self.open_connections = 0
        self.closed_connections = 0
        self._server: asyncio.Server | None = None

    @property
    def uri(self) -> str:
        assert self._server is not None
        return f"tcp://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self._server = await asyncio.start_server(self._handle, host, port)

    async def stop(self) -> None:
        assert self._server is not None
        self._server.close()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.open_connections += 1
        try:
            while (event := await read_event(reader)) is not None:
                self.received.append(event)
                if not await (self.script or FakeStt.behave)(self, event, writer):
                    break
        except ConnectionError:
            pass
        finally:
            writer.close()
            self.closed_connections += 1

    async def behave(self, event: RawEvent, writer: asyncio.StreamWriter) -> bool:
        if event.type == "describe":
            await write_event(writer, make_event("info", INFO))
        elif event.type == "audio-stop":
            await write_event(writer, make_event("transcript", {"text": self.text}))
        return True


async def main() -> None:
    fake = FakeStt(sys.argv[1])
    await fake.start("0.0.0.0", int(sys.argv[2]))
    print("Listening", flush=True)
    while True:
        await asyncio.sleep(1)
        for event in fake.received:
            if event.type != "audio-chunk":
                print(json.dumps(event.header), flush=True)
        fake.received.clear()


if __name__ == "__main__":
    asyncio.run(main())

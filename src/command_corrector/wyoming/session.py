"""One conversation between a client and the speech-to-text, with us in the middle."""

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from ..problems import in_words
from .framing import ProtocolError, RawEvent, connect, make_event, read_event, write_event

CONNECT_SECONDS = 5
SUFFIX = "with Command Corrector"
_LOGGER = logging.getLogger(__name__)

type Correct = Callable[[str, str | None, float | None], Awaitable[str]]  # with what the STT took
type Vocabulary = Callable[[], tuple[Sequence[str], Sequence[str]]]  # names and phrases


class Session:
    """Forwards events in both directions at the same time.

    The speech-to-text may answer before the audio ends, so neither direction waits for the
    other. Only three events are ever touched: the final transcript, the information that is
    shown in Home Assistant and, if the user wants it, the names and phrases of the request.
    """

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        stt_uri: str,
        correct: Correct,
        vocabulary: Vocabulary | None = None,
    ) -> None:
        self._client_reader = reader
        self._client_writer = writer
        self._stt_uri = stt_uri
        self._correct = correct
        self._vocabulary = vocabulary
        self._language: str | None = None
        self._owed = False  # the client is waiting for a transcript
        self._audio_ended: float | None = None

    async def run(self) -> None:
        stt_writer: asyncio.StreamWriter | None = None
        try:
            try:
                async with asyncio.timeout(CONNECT_SECONDS):
                    stt_reader, stt_writer = await connect(self._stt_uri)
            except (OSError, TimeoutError) as error:
                _LOGGER.warning("The speech-to-text cannot be reached: %s", in_words(error))
                await self._tell_error("the speech-to-text cannot be reached")
                return
            await self._forward(stt_reader, stt_writer)
        except (ConnectionError, TimeoutError) as error:
            _LOGGER.debug("A connection was closed: %s", error)
        finally:
            for writer in (stt_writer, self._client_writer):
                if writer is not None:
                    writer.close()
                    with contextlib.suppress(OSError, TimeoutError):
                        async with asyncio.timeout(1):
                            await writer.wait_closed()

    async def _forward(
        self, stt_reader: asyncio.StreamReader, stt_writer: asyncio.StreamWriter
    ) -> None:
        to_stt = asyncio.create_task(self._pump(self._client_reader, stt_writer, self._request))
        to_client = asyncio.create_task(self._pump(stt_reader, self._client_writer, self._answer))
        tasks = {to_stt, to_client}
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if to_stt.done() and not to_client.done() and _failed_writing(to_stt):
                # The speech-to-text stopped listening, but its last words may still be coming.
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(1):
                        await asyncio.wait({to_client})
            if to_client.done() and self._owed:
                await self._tell_error("the speech-to-text closed the connection without answering")
        finally:
            for task in tasks:
                task.cancel()
            for result in await asyncio.gather(*tasks, return_exceptions=True):
                if isinstance(result, ProtocolError):
                    _LOGGER.warning("Something that is not Wyoming was received: %s", result)
                elif isinstance(result, Exception) and not isinstance(result, OSError):
                    raise result

    @staticmethod
    async def _pump(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        change: Callable[[RawEvent], Awaitable[RawEvent]],
    ) -> None:
        while (event := await read_event(reader)) is not None:
            await write_event(writer, await change(event))

    async def _request(self, event: RawEvent) -> RawEvent:
        if event.type == "transcribe":
            self._owed = True
            data = event.data
            language = data.get("language")
            self._language = language if isinstance(language, str) else None
            names, phrases = self._vocabulary() if self._vocabulary is not None else ((), ())
            hints = {"transcript_names": list(names), "transcript_terms": list(phrases)}
            missing = {key: hint for key, hint in hints.items() if hint and not data.get(key)}
            if missing:
                return event.with_data({**data, **missing})
        elif event.type == "audio-start":
            self._owed, self._audio_ended = True, None
        elif event.type == "audio-stop":
            self._audio_ended = time.perf_counter()
        return event

    async def _answer(self, event: RawEvent) -> RawEvent:
        if event.type == "transcript":
            self._owed = False
            text = event.data.get("text")
            if isinstance(text, str):
                language = self._language or event.data.get("language")
                took = None
                if self._audio_ended is not None:
                    took = time.perf_counter() - self._audio_ended
                final = await self._correct(
                    text, language if isinstance(language, str) else None, took
                )
                if final != text:
                    return event.with_data({**event.data, "text": final})
        elif event.type == "error":
            self._owed = False
        elif event.type == "info":
            return rename(event)
        return event

    async def _tell_error(self, message: str) -> None:
        """Answer something, so Home Assistant does not keep waiting."""
        with contextlib.suppress(OSError):
            data = {"text": f"Command Corrector: {message}", "code": "stt-unavailable"}
            await write_event(self._client_writer, make_event("error", data))


def _failed_writing(task: asyncio.Task[Any]) -> bool:
    return not task.cancelled() and isinstance(task.exception(), OSError)


def rename(event: RawEvent) -> RawEvent:
    """Add our name to the speech-to-text, so it can be told apart in Home Assistant."""
    programs = event.data.get("asr")
    if not isinstance(programs, list) or not programs:
        return event
    renamed = [
        {**program, "name": f"{program.get('name', 'Speech-to-text')} {SUFFIX}"}
        if isinstance(program, dict)
        else program
        for program in programs
    ]
    return event.with_data({**event.data, "asr": renamed})

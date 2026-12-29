"""Accepting connections, and saying goodbye to them when the program ends."""

import asyncio
import logging
from typing import Self
from urllib.parse import urlsplit

from .session import Correct, Session, Vocabulary

_LOGGER = logging.getLogger(__name__)


class ProxyServer:
    def __init__(
        self, uri: str, stt_uri: str, correct: Correct, vocabulary: Vocabulary | None = None
    ) -> None:
        self._uri = uri
        self._stt_uri = stt_uri
        self._correct = correct
        self._vocabulary = vocabulary
        self._server: asyncio.Server | None = None
        self._sessions: set[asyncio.Task[None]] = set()

    @property
    def port(self) -> int:
        """Return the port in use, which matters when it was chosen by the system."""
        assert self._server is not None  # noqa: S101 - only tests ask, once it has started
        return int(self._server.sockets[0].getsockname()[1])

    async def __aenter__(self) -> Self:
        parts = urlsplit(self._uri)
        if parts.scheme == "unix":
            self._server = await asyncio.start_unix_server(self._accept, parts.path)
        else:
            self._server = await asyncio.start_server(self._accept, parts.hostname, parts.port)
        _LOGGER.info("Listening on %s, in front of %s", self._uri, self._stt_uri)
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.stop()

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None  # noqa: S101 - asyncio runs this function in a task
        self._sessions.add(task)
        try:
            await Session(reader, writer, self._stt_uri, self._correct, self._vocabulary).run()
        except Exception:  # one session must never bring down the others
            _LOGGER.exception("A session ended with an error")
        finally:
            self._sessions.discard(task)

    async def stop(self, seconds: float = 4) -> None:
        """Stop listening and give the ongoing sentences a moment to finish."""
        if self._server is None:
            return
        self._server.close()
        if self._sessions:
            _, pending = await asyncio.wait(set(self._sessions), timeout=seconds)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        self._server = None

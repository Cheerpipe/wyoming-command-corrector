"""A WebSocket client that can only read.

Every command goes through a closed list. There is no way to call a service, run a sentence or
change anything from here, not even by mistake.
"""

import asyncio
import itertools
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from types import TracebackType
from typing import Any, Self

import aiohttp

from ..problems import in_words
from ..understanding import Source, Understanding

READ_ONLY_COMMANDS = frozenset(
    {
        "auth/current_user",
        "config/area_registry/list",
        "config/device_registry/list",
        "config/entity_registry/get_entries",
        "config/floor_registry/list",
        "conversation/agent/homeassistant/debug",  # interprets a sentence without running it
        "conversation/chat_log/subscribe",  # only listens, and so does the next one
        "conversation/chat_log/subscribe_index",
        "conversation/sentences/list",
        "get_config",
        "get_states",
        "homeassistant/expose_entity/list",
        "subscribe_events",
    }
)
_LOGGER = logging.getLogger(__name__)

type Listener = Callable[[Mapping[str, Any]], bool | None]  # False when it wants no more


class HassError(Exception):
    """Something went wrong while talking to Home Assistant."""


class UnreachableError(HassError):
    """There is no connection, or it was lost."""


class TokenRejectedError(HassError):
    """Home Assistant does not accept the token."""


class NotAllowedError(HassError):
    """The user of the token is not an administrator."""


class CommandError(HassError):
    """Home Assistant answered that a command failed."""


class HassClient:
    """One connection. When it is lost, another client has to be created."""

    def __init__(self, uri: str, token: str) -> None:
        self._uri = uri
        self._token = token
        self._ids = itertools.count(1)
        self._waiting: dict[int, asyncio.Future[Any]] = {}
        self._listeners: dict[int, Listener] = {}
        self._session: aiohttp.ClientSession | None = None
        self._socket: aiohttp.ClientWebSocketResponse | None = None
        self._reader: asyncio.Task[None] | None = None
        self.closed = asyncio.Event()
        self.version = ""

    async def __aenter__(self) -> Self:
        try:
            await self._connect()
        except BaseException:
            await self.close()
            raise
        return self

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        await self.close()

    @classmethod
    async def find(cls, uri: str) -> str:
        """Tell the version of the Home Assistant at an address, without logging in.

        Trying a made-up token would do too, but it would leave a warning in Home Assistant.
        """
        client = cls(uri, "")
        try:
            await client._open()
        finally:
            await client.close()
        return client.version

    async def _open(self) -> aiohttp.ClientWebSocketResponse:
        """Connect up to the point where Home Assistant asks for a token."""
        self._session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_connect=10)
        )
        try:
            async with asyncio.timeout(15):
                # The states of a big home do not fit in the default message size.
                self._socket = await self._session.ws_connect(
                    self._uri, max_msg_size=0, heartbeat=30
                )
                hello = await self._socket.receive_json()
        except aiohttp.WSServerHandshakeError as error:
            raise UnreachableError("something answers there, but not Home Assistant") from error
        except (aiohttp.ClientError, OSError, TypeError, ValueError) as error:
            raise UnreachableError(in_words(error)) from error
        if hello.get("type") != "auth_required":
            raise UnreachableError("something answers there, but not Home Assistant")
        self.version = str(hello.get("ha_version", ""))
        return self._socket

    async def _connect(self) -> None:
        socket = await self._open()
        try:
            async with asyncio.timeout(15):
                await socket.send_json({"type": "auth", "access_token": self._token})
                answer = await socket.receive_json()
        except (aiohttp.ClientError, OSError, TypeError, ValueError) as error:
            raise UnreachableError(in_words(error)) from error
        if answer.get("type") != "auth_ok":
            raise TokenRejectedError("Home Assistant rejected the token")
        self.version = str(answer.get("ha_version", ""))
        self._reader = asyncio.create_task(self._read(socket))

    async def close(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)
        if self._socket is not None:
            await self._socket.close()
        if self._session is not None:
            await self._session.close()
        self._stop()

    async def _read(self, socket: aiohttp.ClientWebSocketResponse) -> None:
        try:
            async for message in socket:
                if message.type is not aiohttp.WSMsgType.TEXT:
                    break
                content = message.json()
                for item in content if isinstance(content, list) else [content]:
                    self._dispatch(item)
        except (aiohttp.ClientError, OSError, ValueError) as error:
            _LOGGER.debug("The connection with Home Assistant failed: %s", in_words(error))
        finally:
            self._stop()

    def _dispatch(self, message: Mapping[str, Any]) -> None:
        number = message.get("id", 0)
        if message.get("type") == "event":
            self._tell(number, message.get("event") or {})
        elif message.get("type") == "result":
            future = self._waiting.pop(number, None)
            if future is None or future.done():
                return
            if message.get("success"):
                future.set_result(message.get("result"))
                return
            error = message.get("error") or {}
            kind = NotAllowedError if error.get("code") == "unauthorized" else CommandError
            future.set_exception(kind(str(error.get("message", "unknown error"))))

    def _tell(self, number: int, event: Mapping[str, Any]) -> None:
        listener = self._listeners.get(number)
        try:
            if listener is not None and listener(event) is False:
                del self._listeners[number]
        except Exception:  # whoever listens must not break the connection
            _LOGGER.exception("An event of Home Assistant could not be read")

    def _stop(self) -> None:
        self.closed.set()
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(UnreachableError("the connection was lost"))
        self._waiting.clear()

    async def ask(self, command: str, **data: Any) -> Any:
        """Send a read-only command and return its result."""
        return await self._send(command, None, data)

    async def _send(self, command: str, listener: Listener | None, data: Mapping[str, Any]) -> Any:
        if command not in READ_ONLY_COMMANDS:
            raise PermissionError(f"{command} is not a read-only command")
        if self._socket is None or self.closed.is_set():
            raise UnreachableError("there is no connection")
        number = next(self._ids)
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._waiting[number] = future
        if listener is not None:
            self._listeners[number] = listener
        try:
            await self._socket.send_json({"id": number, "type": command, **data})
            return await future
        except (aiohttp.ClientError, OSError) as error:
            raise UnreachableError(in_words(error)) from error
        finally:
            self._waiting.pop(number, None)

    async def listen(self, events: Iterable[str], callback: Callable[[str], None]) -> None:
        """Call back with the type of every event of these types."""

        def tell(event: Mapping[str, Any]) -> None:
            callback(str(event.get("event_type", "")))

        for event in events:
            await self._send("subscribe_events", tell, {"event_type": event})

    async def follow_conversations(self, listener: Listener) -> None:
        """Tell when a conversation starts or ends."""
        await self._send("conversation/chat_log/subscribe_index", listener, {})

    async def follow_conversation(self, conversation_id: str, listener: Listener) -> None:
        """Tell what has been said in a conversation, and what is said from now on."""
        data = {"conversation_id": conversation_id}
        await self._send("conversation/chat_log/subscribe", listener, data)

    async def interpret(
        self, sentences: Sequence[str], language: str
    ) -> list[Understanding | None]:
        """Ask what Home Assistant would do with some sentences, without doing it."""
        answer = await self.ask(
            "conversation/agent/homeassistant/debug", sentences=list(sentences), language=language
        )
        results = answer.get("results") or []
        if len(results) != len(sentences):
            raise CommandError("the answer does not have one result per sentence")
        return [parse_understanding(result) for result in results]


def parse_understanding(result: Mapping[str, Any] | None) -> Understanding | None:
    """Read one result. An incomplete match is only a guess, so it does not count."""
    if not result or not result.get("match"):
        return None
    try:
        source = Source(result.get("source") or "builtin")
    except ValueError:
        return None  # a kind of sentence we know nothing about
    if source is Source.TRIGGER:
        return Understanding(source, str(result.get("sentence_template") or ""))
    return Understanding(
        source,
        str(result.get("sentence_template") or ""),
        (result.get("intent") or {}).get("name"),
        dict(result.get("slots") or {}),
        frozenset(
            entity
            for entity, details in (result.get("targets") or {}).items()
            if details.get("matched")
        ),
    )

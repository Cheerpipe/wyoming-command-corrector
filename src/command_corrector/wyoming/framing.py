"""Reading and writing Wyoming events without losing anything.

The official library turns events into classes, and drops the fields it does not know. A proxy
must not do that, so an event keeps its original bytes and is only written again if it changes.
"""

import asyncio
import json
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any
from urllib.parse import urlsplit

MAX_HEADER = 16 * 1024 * 1024  # the information of a server with many models is long
MAX_BODY = 64 * 1024 * 1024


class ProtocolError(Exception):
    """What arrived is not Wyoming."""


@dataclass(frozen=True)
class RawEvent:
    """An event exactly as it came."""

    header: dict[str, Any]
    raw: bytes = field(repr=False)
    extra: bytes = field(default=b"", repr=False)  # the data that travels after the header
    payload: bytes = field(default=b"", repr=False)

    @property
    def type(self) -> str:
        return str(self.header["type"])

    @cached_property
    def data(self) -> dict[str, Any]:
        """Return the data, which may travel in the header, after it or in both places."""
        try:
            extra = json.loads(self.extra) if self.extra else {}
        except ValueError as error:
            raise ProtocolError("the data of an event is not valid") from error
        inline = self.header.get("data") or {}
        if not isinstance(inline, dict) or not isinstance(extra, dict):
            raise ProtocolError("the data of an event is not valid")
        return {**inline, **extra}

    def with_data(self, data: dict[str, Any]) -> RawEvent:
        """Return the same event with other data. The rest of the header stays."""
        header = {k: v for k, v in self.header.items() if k not in {"data", "data_length"}}
        return make_event(header, data, self.payload)


def make_event(
    header: dict[str, Any] | str, data: dict[str, Any] | None = None, payload: bytes = b""
) -> RawEvent:
    header = {"type": header} if isinstance(header, str) else dict(header)
    extra = json.dumps(data, ensure_ascii=False).encode() if data else b""
    if extra:
        header["data_length"] = len(extra)
    if payload:
        header["payload_length"] = len(payload)
    line = json.dumps(header, ensure_ascii=False).encode() + b"\n"
    return RawEvent(header, line + extra + payload, extra, payload)


async def read_event(reader: asyncio.StreamReader) -> RawEvent | None:
    """Read one event, or None when the other side has finished."""
    line = await _read_line(reader)
    if line is None:
        return None
    try:
        header = json.loads(line)
    except ValueError as error:
        raise ProtocolError("the header of an event is not valid") from error
    if not isinstance(header, dict) or not isinstance(header.get("type"), str):
        raise ProtocolError("the header of an event has no type")
    try:
        extra = await reader.readexactly(_length(header, "data_length"))
        payload = await reader.readexactly(_length(header, "payload_length"))
    except asyncio.IncompleteReadError:
        return None  # it was cut in the middle: there is nothing complete to forward
    return RawEvent(header, line + extra + payload, extra, payload)


async def write_event(writer: asyncio.StreamWriter, event: RawEvent) -> None:
    """Send an event. If the other side is slow it waits, so audio never piles up in memory."""
    writer.write(event.raw)
    await writer.drain()


async def _read_line(reader: asyncio.StreamReader) -> bytes | None:
    line = b""
    while len(line) <= MAX_HEADER:
        try:
            return line + await reader.readuntil(b"\n")
        except asyncio.LimitOverrunError as error:
            line += await reader.readexactly(error.consumed)
        except asyncio.IncompleteReadError:
            return None
    raise ProtocolError("the header of an event is too long")


def _length(header: dict[str, Any], name: str) -> int:
    length = header.get(name) or 0
    if not isinstance(length, int) or not 0 <= length <= MAX_BODY:
        raise ProtocolError(f"the {name} of an event is not valid")
    return length


async def connect(uri: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Open a connection to a `tcp://` or `unix://` address."""
    parts = urlsplit(uri)
    if parts.scheme == "unix":
        return await asyncio.open_unix_connection(parts.path)
    return await asyncio.open_connection(parts.hostname, parts.port)

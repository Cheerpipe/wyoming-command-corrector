"""The question Docker asks every minute. It imports as little as possible, so it is cheap."""

import asyncio
from urllib.parse import urlsplit

from .addresses import DEFAULT_URI, normalize_wyoming
from .wyoming.framing import ProtocolError, connect, make_event, read_event, write_event


async def is_healthy(uri: str) -> bool:
    """Tell whether the proxy answers. If the speech-to-text is off, an error is an answer too."""
    parts = urlsplit(normalize_wyoming(uri.strip() or DEFAULT_URI))
    if parts.scheme == "tcp":
        host = {"0.0.0.0": "127.0.0.1", "::": "[::1]"}.get(  # noqa: S104 - it is only compared
            parts.hostname or "", parts.hostname
        )
        uri = f"tcp://{host}:{parts.port}"
    try:
        async with asyncio.timeout(8):
            reader, writer = await connect(uri)
            try:
                await write_event(writer, make_event("describe"))
                return await read_event(reader) is not None
            finally:
                writer.close()
    except OSError, TimeoutError, ProtocolError:
        return False

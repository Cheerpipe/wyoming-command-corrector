"""Commands for people: is everything connected, and why was this corrected."""

import asyncio
from typing import Any
from urllib.parse import urlsplit

from .engine.decision import Outcome
from .hass.client import (
    HassClient,
    HassError,
    NotAllowedError,
    TokenRejectedError,
)
from .hass.snapshot import read_home
from .languages import AVAILABLE
from .service import CorrectionService, describe
from .settings import DEFAULT_URI, Settings, normalize_wyoming
from .understanding import Understanding
from .wyoming.framing import ProtocolError, connect, make_event, read_event, write_event

# `setup` uses these numbers to ask again only for what failed.
EXIT_HASS_ADDRESS = 10
EXIT_HASS_TOKEN = 11
EXIT_HASS_PERMISSION = 12
EXIT_STT = 20


async def check(settings: Settings, what: str, *, only_language: bool = False) -> int:
    """Try each connection. Returns the code of the first thing that fails."""
    code = 0
    if what in {"all", "hass"}:
        code = await _check_hass(settings, only_language)
    if what in {"all", "stt"} and not only_language:
        stt = await _check_stt(settings)
        code = code or stt
    return code


async def _check_hass(settings: Settings, only_language: bool) -> int:
    address = settings.hass_uri
    try:
        async with HassClient(address, settings.hass_token) as client:
            home = await read_home(client)
    except TokenRejectedError:
        print("Home Assistant answers, but it rejects the token.")
        return EXIT_HASS_TOKEN
    except NotAllowedError:
        print("The token works, but its user is not an administrator.")
        return EXIT_HASS_PERMISSION
    except HassError as error:
        print(f"Home Assistant cannot be reached at {address}: {error}")
        return EXIT_HASS_ADDRESS
    if only_language:
        print(home.language.split("-")[0])
        return 0
    print(
        f"Home Assistant {client.version} answers: {len(home.entities)} entities exposed to "
        f"Assist, {len(home.areas)} areas and {len(home.triggers)} automation sentences."
    )
    if home.language.split("-")[0] not in AVAILABLE:
        print(f"Its language ({home.language}) is not supported yet.")
    return 0


async def _check_stt(settings: Settings) -> int:
    try:
        info = await _describe(settings.stt_uri)
    except (OSError, TimeoutError, ProtocolError) as error:
        print(f"The speech-to-text cannot be reached at {settings.stt_uri}: {error or 'no answer'}")
        return EXIT_STT
    programs = [p for p in info.get("asr") or [] if isinstance(p, dict) and p.get("installed")]
    if not programs:
        print(f"Something answers at {settings.stt_uri}, but it is not a speech-to-text.")
        return EXIT_STT
    print(f"The speech-to-text answers: {programs[0].get('name')}.")
    return 0


async def _describe(uri: str) -> dict[str, Any]:
    async with asyncio.timeout(10):
        reader, writer = await connect(uri)
        try:
            await write_event(writer, make_event("describe"))
            while (event := await read_event(reader)) is not None:
                if event.type == "info":
                    return event.data
        finally:
            writer.close()
    raise ProtocolError("it closed the connection")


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


async def explain(settings: Settings, text: str, language: str | None) -> int:
    """Show each part of a decision, asking the real Home Assistant."""
    service = CorrectionService(settings)
    try:
        async with HassClient(settings.hass_uri, settings.hass_token) as client:
            await service.load_files()
            await service.use(await read_home(client))
            service.interpreter = client
            decision = await service.decide(text, language)
            answer = await client.interpret(
                [decision.result], service.language_for(language) or "en"
            )
    except HassError as error:
        print(f"Home Assistant is not available: {error}")
        return EXIT_HASS_ADDRESS
    print(f"Heard:   {text}")
    print(f"Result:  {decision.result}")
    print(f"Reason:  {describe(decision)}")
    for part in decision.parts:
        if part.kind == "extra":
            print("  extra: one word that nobody knows was ignored")
        else:
            print(f"  {part.kind}: {part.heard} -> {part.matched} ({part.score:.0%})")
    if decision.outcome is not Outcome.CORRECTED and decision.parts:
        print("  (this is what came closest, but it was not enough)")
    print(f"Home Assistant: {_what_it_does(answer[0])}")
    return 0


def _what_it_does(understood: Understanding | None) -> str:
    if understood is None:
        return "does not understand the result"
    if understood.intent is None:
        return f"it is the sentence of an automation ({understood.template})"
    targets = ", ".join(sorted(understood.targets)) or "nothing in particular"
    return f"{understood.intent}, for {targets}"

"""A small Home Assistant: the WebSocket commands the corrector uses, over an invented home.

It can also run alone: uv run python -m fakes.hass es 8123
"""

import asyncio
import sys
from collections import Counter
from typing import Any

from aiohttp import WSCloseCode, WSMsgType, web

from command_corrector.catalog.models import Home
from command_corrector.grammar import LocalGrammar
from command_corrector.understanding import Source, Understanding

TOKEN = "a-token-that-only-works-here"


def registries(home: Home) -> dict[str, Any]:
    """Describe a home as Home Assistant does, with its peculiarities.

    The first name of an entity comes as a `null` alias, and half of the areas are inherited
    from the device.
    """
    entries, states, devices = {}, [], []
    for number, entity in enumerate(home.entities):
        by_device = number % 2 == 0
        devices.append({"id": f"d{number}", "area_id": entity.area_id if by_device else None})
        entries[entity.entity_id] = {
            "entity_id": entity.entity_id,
            "aliases": [None, *entity.names[1:]] if entity.names else [],
            "area_id": None if by_device else entity.area_id,
            "device_id": f"d{number}",
            "disabled_by": None,
        }
        attributes = {
            "friendly_name": (*entity.names, "Nameless")[0],
            "device_class": entity.device_class,
        }
        states.append({"entity_id": entity.entity_id, "state": "off", "attributes": attributes})
    return {
        "homeassistant/expose_entity/list": {
            "exposed_entities": {e.entity_id: {"conversation": True} for e in home.entities}
            | {"light.hidden": {"conversation": False}}
        },
        "config/entity_registry/get_entries": entries,
        "get_states": states,
        "config/device_registry/list": devices,
        "config/area_registry/list": [
            {
                "area_id": a.area_id,
                "name": a.names[0],
                "aliases": list(a.names[1:]),
                "floor_id": a.floor_id,
            }
            for a in home.areas
        ],
        "config/floor_registry/list": [
            {"floor_id": f.floor_id, "name": f.names[0], "aliases": list(f.names[1:])}
            for f in home.floors
        ],
        "conversation/sentences/list": {"trigger_sentences": list(home.triggers)},
        "auth/current_user": {"is_admin": True},
    }


class FakeHass:
    def __init__(self, home: Home, token: str = TOKEN) -> None:
        self.token = token
        self.admin = True
        self.tells_who_answers = True
        self.state = "RUNNING"
        self.delay = 0.0
        self.version = "2026.12.4"
        self.commands: Counter[str] = Counter()
        self.connections = 0
        self.rejected = 0
        self._sockets: set[web.WebSocketResponse] = set()
        self._subscriptions: list[tuple[web.WebSocketResponse, int, str]] = []
        self._chats: dict[str, list[dict[str, Any]]] = {}
        self._runner: web.AppRunner | None = None
        self.port = 0
        self.use(home)

    def use(self, home: Home) -> None:
        self.home = home
        self.answers = registries(home)
        self._grammars: dict[str, LocalGrammar] = {}

    @property
    def uri(self) -> str:
        return f"ws://127.0.0.1:{self.port}/api/websocket"

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> None:
        app = web.Application()
        app.router.add_get("/api/websocket", self._handle)
        self._runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, host, port or self.port)
        await site.start()
        self.port = self._runner.addresses[0][1]

    async def stop(self) -> None:
        await self.drop_everyone()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def drop_everyone(self) -> None:
        for socket in list(self._sockets):
            await socket.close(code=WSCloseCode.GOING_AWAY)

    async def fire(self, event_type: str) -> None:
        for socket, number, wanted in self._subscriptions:
            if wanted == event_type and not socket.closed:
                await socket.send_json(
                    {"id": number, "type": "event", "event": {"event_type": event_type}}
                )

    async def chat(self, conversation: str, text: str, *answers: dict[str, Any]) -> None:
        """Have a turn of a conversation, with the same notices Home Assistant sends."""
        said = {"role": "user", "content": text}
        if conversation in self._chats:
            await self._chat_event(conversation, "content_added", {"content": said})
        else:
            self._chats[conversation] = [{"role": "system", "content": ""}, said]
            chat = {"chat_log": {"content": list(self._chats[conversation])}}
            await self._chat_event("index", "created", chat, conversation)
            await asyncio.sleep(0.05)
        # It also tells it in the middle of a turn, when the model receives its instructions.
        await self._chat_event(conversation, "updated", {"chat_log": {"content": [said]}})
        for answer in answers:
            content = {"role": "assistant", **answer}
            await self._chat_event(conversation, "content_added", {"content": content})

    async def forget_chat(self, conversation: str) -> None:
        del self._chats[conversation]
        for channel in ("index", conversation):
            await self._chat_event(channel, "deleted", {}, conversation)

    async def _chat_event(
        self, channel: str, kind: str, data: dict[str, Any], conversation: str | None = None
    ) -> None:
        event = {
            "conversation_id": conversation or channel,
            "event_type": kind,
            "data": data,
        }
        for socket, number, wanted in self._subscriptions:
            if wanted == f"chat/{channel}" and not socket.closed:
                await socket.send_json({"id": number, "type": "event", "event": event})

    async def _handle(self, request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        self.connections += 1
        await socket.send_json({"type": "auth_required", "ha_version": self.version})
        message = await socket.receive()
        if message.type is not WSMsgType.TEXT:
            return socket  # it only wanted to know who answers here
        if message.json().get("access_token") != self.token:
            self.rejected += 1
            await socket.send_json({"type": "auth_invalid", "message": "Invalid access token"})
            await socket.close()
            return socket
        await socket.send_json({"type": "auth_ok", "ha_version": self.version})
        self._sockets.add(socket)
        try:
            async for message in socket:
                await self._answer(socket, message.json())
        finally:
            self._sockets.discard(socket)
        return socket

    async def _answer(self, socket: web.WebSocketResponse, message: dict[str, Any]) -> None:
        command, number = message["type"], message["id"]
        self.commands[command] += 1
        if not self.admin and command in {
            "homeassistant/expose_entity/list",
            "conversation/sentences/list",
            "subscribe_events",
            "conversation/chat_log/subscribe_index",
        }:
            error = {"code": "unauthorized", "message": "Unauthorized"}
            await socket.send_json(
                {"id": number, "type": "result", "success": False, "error": error}
            )
            return
        result: Any = None
        if command == "subscribe_events":
            self._subscriptions.append((socket, number, message["event_type"]))
        elif command == "conversation/chat_log/subscribe_index" and self.tells_who_answers:
            self._subscriptions.append((socket, number, "chat/index"))
        elif command == "conversation/chat_log/subscribe":
            conversation = message["conversation_id"]
            self._subscriptions.append((socket, number, f"chat/{conversation}"))
            await socket.send_json({"id": number, "type": "result", "success": True})
            data = {"content": self._chats[conversation]}
            event = {"event_type": "initial_state", "data": data}
            await socket.send_json({"id": number, "type": "event", "event": event})
            return
        elif command == "get_config":
            result = {"language": self.home.language, "state": self.state}
        elif command == "conversation/agent/homeassistant/debug":
            await asyncio.sleep(self.delay)
            result = {
                "results": [self._debug(s, message["language"]) for s in message["sentences"]]
            }
        elif command in self.answers:
            result = self.answers[command]
        else:
            error = {"code": "unknown_command", "message": "Unknown command."}
            await socket.send_json(
                {"id": number, "type": "result", "success": False, "error": error}
            )
            return
        await socket.send_json({"id": number, "type": "result", "success": True, "result": result})

    def _debug(self, sentence: str, language: str) -> dict[str, Any] | None:
        grammar = self._grammars.setdefault(language, LocalGrammar(language, self.home))
        return as_debug(grammar.understand(sentence))


def as_debug(understood: Understanding | None) -> dict[str, Any] | None:
    if understood is None:
        return None
    result: dict[str, Any] = {
        "match": True,
        "source": understood.source.value,
        "sentence_template": understood.template,
    }
    if understood.source is not Source.TRIGGER:
        result |= {
            "intent": {"name": understood.intent},
            "slots": dict(understood.slots),
            "targets": {entity: {"matched": True} for entity in understood.targets},
        }
    return result


async def main() -> None:
    from accuracy import load_home

    language, port = sys.argv[1], int(sys.argv[2])
    fake = FakeHass(load_home(language))
    await fake.start("0.0.0.0", port)
    print(f"Listening on {fake.port}. The token is {TOKEN}", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())

"""What the corrector expects from Home Assistant, checked against a real one.

The Home Assistant is disposable and its home is invented. It is prepared by writing its files
before it starts, so not even here is there a command that changes something.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiohttp
import pytest
import yaml

from command_corrector.addresses import normalize_hass
from command_corrector.hass.client import (
    READ_ONLY_COMMANDS,
    CommandError,
    HassClient,
    NotAllowedError,
    TokenRejectedError,
)
from command_corrector.hass.snapshot import read_home
from command_corrector.service import CorrectionService
from command_corrector.settings import load_settings
from command_corrector.understanding import Source
from command_corrector.wyoming.server import ProxyServer
from fakes.stt import FakeStt

pytestmark = pytest.mark.contract
IMAGE = os.environ.get("HASS_IMAGE", "ghcr.io/home-assistant/home-assistant:2026.12")
NOW = "2026-01-01T00:00:00+00:00"
KEY = "0" * 128
PROXY_PORT = 10397  # Home Assistant has it written before the proxy starts


@dataclass(frozen=True)
class Server:
    uri: str

    def token(self, user: str) -> str:
        """Sign a token, as Home Assistant does with the key that is in its files."""

        def encode(content: dict[str, Any]) -> str:
            raw = json.dumps(content).encode()
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

        now = int(time.time())
        text = f"{encode({'alg': 'HS256', 'typ': 'JWT'})}." + encode(
            {"iss": f"{user}-token", "iat": now, "exp": now + 3600}
        )
        signature = hmac.digest(KEY.encode(), text.encode(), hashlib.sha256)
        return f"{text}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"

    def client(self, user: str = "admin") -> HassClient:
        return HassClient(normalize_hass(self.uri), self.token(user))


def light(name: str) -> dict[str, Any]:
    return {"name": name, "unique_id": name, "state": "{{ true }}", "turn_on": [], "turn_off": []}


CONFIGURATION: dict[str, Any] = {
    "homeassistant": {"name": "Casa inventada", "language": "es", "country": "CL"},
    "api": {},
    "conversation": {},
    "stt": {},
    "template": [{"light": [light(name) for name in ("Velador", "Farol", "Secreta", "Muda")]}],
    "intent_script": {"Regar": {"speech": {"text": "Listo"}}},
    "automation": [
        {
            "alias": "Dormir",
            "triggers": [{"trigger": "conversation", "command": ["hora de dormir"]}],
            "actions": [],
        },
        {
            "alias": "Recordar",
            "triggers": [{"trigger": "conversation", "command": ["(recuérdame|anota) {cosa}"]}],
            "actions": [],
        },
    ],
}
SENTENCES = {"language": "es", "intents": {"Regar": {"data": [{"sentences": ["riega el huerto"]}]}}}


def entity(name: str, *, area: str | None, exposed: bool, aliases: list[Any]) -> dict[str, Any]:
    """An entry of the registry, in the format of version 1.24."""
    unused = """config_entry_id config_subentry_id compat_name device_class device_id disabled_by
        entity_category hidden_by icon name original_device_class original_icon previous_unique_id
        suggested_object_id translation_key unit_of_measurement"""
    return dict.fromkeys(unused.split()) | {
        "aliases": [alias for alias in aliases if alias],
        "aliases_v2": aliases,
        "area_id": area,
        "capabilities": {},
        "categories": {},
        "created_at": NOW,
        "entity_id": f"light.{name.lower()}",
        "has_entity_name": False,
        "id": uuid.uuid4().hex,
        "labels": [],
        "modified_at": NOW,
        "object_id_base": name,
        "options": {"conversation": {"should_expose": exposed}},
        "original_name": name,
        "platform": "template",
        "supported_features": 0,
        "unique_id": name,
    }


def user(name: str, group: str) -> dict[str, Any]:
    return {
        "id": name,
        "name": name,
        "group_ids": [group],
        "is_owner": name == "admin",
        "is_active": True,
        "system_generated": False,
        "local_only": False,
    }


def refresh_token(user_id: str) -> dict[str, Any]:
    return {
        "id": f"{user_id}-token",
        "user_id": user_id,
        "client_id": None,
        "client_name": user_id,
        "client_icon": None,
        "token_type": "long_lived_access_token",
        "created_at": NOW,
        "access_token_expiration": 3600.0,
        "token": "0" * 128,
        "jwt_key": KEY,
        "last_used_at": None,
        "last_used_ip": None,
        "expire_at": None,
        "credential_id": None,
        "version": None,
    }


STORAGE: dict[str, tuple[int, int, dict[str, Any]]] = {
    "onboarding": (4, 1, {"done": ["user", "core_config", "integration", "analytics"]}),
    "auth": (
        1,
        1,
        {
            "users": [user("admin", "system-admin"), user("guest", "system-users")],
            "groups": [{"id": f"system-{name}"} for name in ("admin", "users", "read-only")],
            "credentials": [],
            "refresh_tokens": [refresh_token("admin"), refresh_token("guest")],
        },
    ),
    "core.floor_registry": (
        1,
        1,
        {
            "floors": [
                {
                    "floor_id": "arriba",
                    "name": "Piso de arriba",
                    "level": 2,
                    "icon": None,
                    "aliases": ["Altillo"],
                }
            ]
        },
    ),
    "core.area_registry": (
        1,
        8,
        {
            "areas": [
                {
                    "id": area,
                    "name": name,
                    "aliases": aliases,
                    "floor_id": floor,
                    "icon": None,
                    "labels": [],
                    "picture": None,
                    "humidity_entity_id": None,
                    "temperature_entity_id": None,
                    "created_at": NOW,
                    "modified_at": NOW,
                }
                for area, name, aliases, floor in (
                    ("dormitorio", "Dormitorio", ["Pieza"], "arriba"),
                    ("terraza", "Terraza", [], None),
                )
            ]
        },
    ),
    "core.entity_registry": (
        1,
        24,
        {
            "entities": [
                entity("Velador", area="dormitorio", exposed=True, aliases=[None, "Lámpara chica"]),
                entity("Farol", area="terraza", exposed=True, aliases=["Linterna"]),
                entity("Secreta", area="terraza", exposed=False, aliases=[None]),
                entity("Muda", area="terraza", exposed=True, aliases=[]),
            ],
            "deleted_entities": [],
            "settings": {"entity_id_parts": None},
        },
    ),
    "core.config_entries": (
        1,
        5,
        {
            "entries": [
                {
                    "created_at": NOW,
                    "data": {"host": "host.docker.internal", "port": PROXY_PORT},
                    "disabled_by": None,
                    "discovery_keys": {},
                    "domain": "wyoming",
                    "entry_id": uuid.uuid4().hex,
                    "minor_version": 1,
                    "modified_at": NOW,
                    "options": {},
                    "pref_disable_new_entities": False,
                    "pref_disable_polling": False,
                    "source": "user",
                    "subentries": [],
                    "title": "Corrector",
                    "unique_id": None,
                    "version": 1,
                }
            ]
        },
    ),
}


def docker(*arguments: str) -> str:
    result = subprocess.run(
        ["docker", *arguments], capture_output=True, text=True, timeout=600, check=False
    )
    assert result.returncode == 0, result.stderr
    return result.stdout + result.stderr


@pytest.fixture(scope="session")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    config = tmp_path_factory.mktemp("hass")
    storage, sentences = config / ".storage", config / "custom_sentences" / "es"
    storage.mkdir()
    sentences.mkdir(parents=True)
    (config / "configuration.yaml").write_text(yaml.safe_dump(CONFIGURATION, allow_unicode=True))
    (sentences / "huerto.yaml").write_text(yaml.safe_dump(SENTENCES, allow_unicode=True))
    for key, (version, minor, data) in STORAGE.items():
        content = {"version": version, "minor_version": minor, "key": key, "data": data}
        (storage / key).write_text(json.dumps(content))
    name = f"command-corrector-contract-{uuid.uuid4().hex[:8]}"
    docker(
        "run",
        "--detach",
        f"--name={name}",
        "--publish=127.0.0.1::8123",
        "--add-host=host.docker.internal:host-gateway",
        IMAGE,
    )
    # Copied and not mounted: Home Assistant runs as root and would leave files nobody can remove.
    docker("stop", name)
    docker("cp", f"{config}/.", f"{name}:/config")
    docker("start", name)
    try:
        port = docker("port", name, "8123/tcp").split(":")[-1].strip()
        yield Server(f"http://127.0.0.1:{port}")
    finally:
        docker("rm", "--force", "--volumes", name)


@pytest.fixture
async def running(server: Server) -> AsyncIterator[Server]:
    """The same one for every test, once it has finished starting."""
    async with asyncio.timeout(180):
        while True:
            try:
                async with server.client() as client:
                    if (await client.ask("get_config"))["state"] == "RUNNING":
                        break
            except Exception:  # noqa: S110 - it is starting, anything can happen
                pass
            await asyncio.sleep(1)
    yield server


async def test_the_home(running: Server) -> None:
    async with running.client() as client:
        assert client.version.startswith("2026.12")
        home = await read_home(client)
    assert home.language == "es"
    names = {entity.entity_id: entity.names for entity in home.entities}
    assert names == {
        "light.velador": ("Velador", "Lámpara chica"),
        "light.farol": ("Linterna",),
        "light.muda": (),
    }
    areas = {area.area_id: (area.names, area.floor_id) for area in home.areas}
    assert areas == {
        "dormitorio": (("Dormitorio", "Pieza"), "arriba"),
        "terraza": (("Terraza",), None),
    }
    assert [floor.names for floor in home.floors] == [("Piso de arriba", "Altillo")]
    assert {entity.area_id for entity in home.entities} == {"dormitorio", "terraza"}
    assert set(home.triggers) == {"hora de dormir", "(recuérdame|anota) {cosa}"}


async def test_interpreting_without_running(running: Server) -> None:
    async with running.client() as client:
        builtin, custom, trigger, wildcard, area, partial, nothing, hidden = await client.interpret(
            [
                "enciende Velador",
                "riega el huerto",
                "hora de dormir",
                "anota comprar pan",
                "apaga las luces del dormitorio",
                "enciende el candelabro",
                "qué lindo día hace hoy",
                "enciende Farol",
            ],
            "es",
        )
    assert builtin is not None
    assert (builtin.source, builtin.intent) == (Source.BUILTIN, "HassTurnOn")
    assert builtin.targets == {"light.velador"}
    assert custom is not None
    assert (custom.source, custom.intent) == (Source.CUSTOM, "Regar")
    assert trigger is not None
    assert (trigger.source, trigger.template) == (Source.TRIGGER, "hora de dormir")
    assert wildcard is not None
    assert "{cosa}" in wildcard.template
    assert area is not None
    assert "light.velador" in area.targets
    assert partial is None
    assert nothing is None
    assert hidden is None, "an entity whose aliases do not include its name cannot be called by it"


async def test_every_command_is_accepted(running: Server) -> None:
    arguments: dict[str, dict[str, Any]] = {
        "config/entity_registry/get_entries": {"entity_ids": ["light.velador"]},
        "conversation/agent/homeassistant/debug": {"sentences": ["hola"], "language": "es"},
        "subscribe_events": {"event_type": "area_registry_updated"},
    }
    async with running.client() as client:
        for command in sorted(READ_ONLY_COMMANDS - {"conversation/chat_log/subscribe"}):
            await client.ask(command, **arguments.get(command, {}))
        # Nobody talks to this one, so there is no conversation to follow.
        with pytest.raises(CommandError, match="not found"):
            await client.ask("conversation/chat_log/subscribe", conversation_id="none")


async def test_who_cannot_enter(running: Server) -> None:
    async with running.client("guest") as client:
        with pytest.raises(NotAllowedError):
            await read_home(client)
    with pytest.raises(TokenRejectedError):
        async with running.client("stranger"):
            pass
    assert (await HassClient.find(normalize_hass(running.uri))).startswith("2026.12")


async def test_corrections_are_confirmed(running: Server, tmp_path: Path) -> None:
    settings = load_settings(
        {
            "HASS_URI": running.uri,
            "HASS_TOKEN": "x",
            "STT_URI": "tcp://none:1",
            "DATA_DIR": str(tmp_path),
        }
    )
    service = CorrectionService(settings)
    async with running.client() as client:
        await service.use(await read_home(client))
        service.interpreter = client
        for heard, expected in (
            ("ensiende la lus del belador", "enciende Velador"),
            ("apaga la linterna", "apaga la linterna"),
            ("ora de dormir", "hora de dormir"),
            ("no apagues el belador", "no apagues el belador"),
            ("qué lindo día hace hoy", "qué lindo día hace hoy"),
        ):
            assert await service.correct(heard, "es") == expected


async def test_the_voice_of_home_assistant_goes_through(running: Server) -> None:
    """Home Assistant's own Wyoming client, from audio to corrected text."""
    stt = FakeStt("ensiende la lus del belador")
    await stt.start()

    async def correct(text: str, language: str | None, _: float | None) -> str:
        assert language == "es"
        return "enciende Velador" if text == stt.text else text

    headers = {
        "Authorization": f"Bearer {running.token('admin')}",
        "X-Speech-Content": "format=wav; codec=pcm; sample_rate=16000; bit_rate=16; channel=1; "
        "language=es",
    }
    audio = os.urandom(64_000)
    async with (
        ProxyServer(f"tcp://0.0.0.0:{PROXY_PORT}", stt.uri, correct),
        aiohttp.ClientSession(headers=headers) as session,
        asyncio.timeout(60),
    ):
        url = f"{running.uri}/api/stt/stt.fake_stt_with_command_corrector"
        while True:  # Home Assistant tries again by itself until it finds the proxy
            async with session.post(url, data=audio) as response:
                if response.status == 200:
                    answer = await response.json()
                    break
            await asyncio.sleep(1)
    assert answer == {"text": "enciende Velador", "result": "success"}
    received = b"".join(event.payload for event in stt.received if event.type == "audio-chunk")
    assert received == audio
    await stt.stop()

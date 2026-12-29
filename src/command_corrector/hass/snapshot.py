"""Turning the registries of Home Assistant into a picture of the home."""

import asyncio
from collections.abc import Iterable, Mapping
from typing import Any

from ..catalog.models import Area, Entity, Floor, Home
from .client import HassClient

type Row = Mapping[str, Any]


async def read_home(client: HassClient) -> Home:
    """Read everything Assist can use. It takes several questions, asked at the same time."""
    exposed_answer, config = await asyncio.gather(
        client.ask("homeassistant/expose_entity/list"), client.ask("get_config")
    )
    exposed = [
        entity_id
        for entity_id, assistants in exposed_answer["exposed_entities"].items()
        if assistants.get("conversation")
    ]
    entries, states, devices, areas, floors, sentences = await asyncio.gather(
        client.ask("config/entity_registry/get_entries", entity_ids=exposed),
        client.ask("get_states"),
        client.ask("config/device_registry/list"),
        client.ask("config/area_registry/list"),
        client.ask("config/floor_registry/list"),
        client.ask("conversation/sentences/list"),
    )
    return build_home(
        language=config.get("language") or "en",
        exposed=exposed,
        entries=entries,
        states=states,
        devices=devices,
        areas=areas,
        floors=floors,
        triggers=sentences.get("trigger_sentences") or [],
    )


def build_home(
    *,
    language: str,
    exposed: Iterable[str],
    entries: Mapping[str, Row | None],
    states: Iterable[Row],
    devices: Iterable[Row],
    areas: Iterable[Row],
    floors: Iterable[Row],
    triggers: Iterable[str],
) -> Home:
    """Combine the answers with the same rules Home Assistant follows."""
    states_by_id = {state["entity_id"]: state for state in states}
    devices_by_id = {device["id"]: device for device in devices}
    entities = []
    for entity_id in exposed:
        state, entry = states_by_id.get(entity_id), entries.get(entity_id)
        if state is None or (entry and entry.get("disabled_by")):
            continue  # Assist only looks at entities that have a state
        attributes = state.get("attributes") or {}
        full_name = str(attributes.get("friendly_name") or entity_id.partition(".")[2])
        # Without names it can still be one of the lights of an area.
        names = _entity_names(entry, full_name)
        area = _area(entry, devices_by_id)
        entities.append(Entity(entity_id, names, area, attributes.get("device_class")))
    return Home(
        language,
        tuple(entities),
        tuple(
            Area(
                area["area_id"],
                _unique([area["name"], *(area.get("aliases") or [])]),
                area.get("floor_id"),
            )
            for area in areas
        ),
        tuple(
            Floor(floor["floor_id"], _unique([floor["name"], *(floor.get("aliases") or [])]))
            for floor in floors
        ),
        tuple(dict.fromkeys(str(sentence) for sentence in triggers)),
    )


def _entity_names(entry: Row | None, full_name: str) -> tuple[str, ...]:
    """Return the names Assist accepts for an entity.

    In the list of aliases, `null` means "the full name goes here". An empty list means that the
    entity has no name to be called by, so it must not be replaced with the one on the screen.
    """
    if entry is None:
        return _unique([full_name])
    aliases = entry.get("aliases")
    if aliases is None:
        aliases = []
    return _unique(full_name if alias is None else alias for alias in aliases)


def _area(entry: Row | None, devices: Mapping[str, Row]) -> str | None:
    """Return the area of an entity: its own, the one of its device or of the parent device."""
    if entry is None:
        return None
    if entry.get("area_id"):
        return str(entry["area_id"])
    device = devices.get(entry.get("device_id") or "")
    if device is None:
        return None
    if not device.get("area_id"):
        device = devices.get(device.get("parent_device_id") or "", device)
    area = device.get("area_id")
    return str(area) if area else None


def _unique(names: Iterable[str | None]) -> tuple[str, ...]:
    cleaned = (" ".join(str(name).split()) for name in names if name)
    return tuple(dict.fromkeys(name for name in cleaned if name))

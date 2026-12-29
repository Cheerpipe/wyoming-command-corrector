"""The home as plain immutable data. It knows nothing about networks or files."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class Entity:
    """An entity exposed to Assist, with every name Assist accepts for it."""

    entity_id: str
    names: tuple[str, ...]
    area_id: str | None = None
    device_class: str | None = None

    @property
    def domain(self) -> str:
        return self.entity_id.partition(".")[0]


@dataclass(frozen=True, slots=True)
class Area:
    area_id: str
    names: tuple[str, ...]
    floor_id: str | None = None


@dataclass(frozen=True, slots=True)
class Floor:
    floor_id: str
    names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Home:
    """Everything the corrector knows about a home at one moment."""

    language: str = "en"
    entities: tuple[Entity, ...] = ()
    areas: tuple[Area, ...] = ()
    floors: tuple[Floor, ...] = ()
    triggers: tuple[str, ...] = ()
    areas_by_id: Mapping[str, Area] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "areas_by_id", {area.area_id: area for area in self.areas})

    def to_dict(self) -> dict[str, Any]:
        """Return plain data that can be written as JSON or YAML."""
        return {
            "language": self.language,
            "floors": [{"id": f.floor_id, "names": list(f.names)} for f in self.floors],
            "areas": [
                {"id": a.area_id, "names": list(a.names), "floor": a.floor_id} for a in self.areas
            ],
            "entities": [
                {
                    "id": e.entity_id,
                    "names": list(e.names),
                    "area": e.area_id,
                    "device_class": e.device_class,
                }
                for e in self.entities
            ],
            "triggers": list(self.triggers),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Home:
        """Build a home from the data `to_dict` returns."""
        return cls(
            language=data["language"],
            floors=tuple(Floor(f["id"], tuple(f["names"])) for f in data["floors"]),
            areas=tuple(Area(a["id"], tuple(a["names"]), a.get("floor")) for a in data["areas"]),
            entities=tuple(
                Entity(e["id"], tuple(e["names"]), e.get("area"), e.get("device_class"))
                for e in data["entities"]
            ),
            triggers=tuple(data["triggers"]),
        )

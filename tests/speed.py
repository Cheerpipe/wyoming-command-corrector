"""Measures the engine with a big invented home. Run it with: uv run python tests/speed.py"""

import resource
import statistics
import sys
import time
from itertools import product

from accuracy import LANGUAGES, load_home, load_phrases
from command_corrector.catalog.index import HomeIndex
from command_corrector.catalog.models import Entity, Home
from command_corrector.engine.core import Engine
from command_corrector.languages import load_pack


def big_home(language: str, size: int = 500) -> Home:
    """Repeat the names of the invented home in combinations until there are enough entities."""
    home = load_home(language)
    entities = list(home.entities)
    for (number, entity), area in product(enumerate(home.entities), home.areas):
        if len(entities) >= size:
            break
        name = f"{entity.names[0]} {area.names[0]}"
        entities.append(
            Entity(f"{entity.domain}.big_{number}_{area.area_id}", (name,), area.area_id)
        )
    return Home(language, tuple(entities), home.areas, home.floors, home.triggers)


def times(language: str) -> tuple[float, list[float]]:
    """Return the seconds to build the indexes and the milliseconds of every sentence."""
    home, pack = big_home(language), load_pack(language)
    start = time.perf_counter()
    engine = Engine(HomeIndex(home, pack))
    building = time.perf_counter() - start
    spent = []
    for phrase in load_phrases(language, "tuning"):
        start = time.perf_counter()
        engine.correct(phrase.said)
        spent.append((time.perf_counter() - start) * 1000)
    return building, spent


def main() -> None:
    for language in LANGUAGES:
        building, spent = times(language)
        print(
            f"{language}: p50 {statistics.median(spent):.1f} ms,"
            f" p95 {statistics.quantiles(spent, n=20)[18]:.1f} ms, max {max(spent):.1f} ms,"
            f" indexes {building:.2f} s"
        )
    memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(f"memory: {memory / (1024 if sys.platform == 'linux' else 1024 * 1024):.0f} MB")


if __name__ == "__main__":
    main()

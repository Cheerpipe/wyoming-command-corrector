"""An engine per language over the invented homes."""

from functools import lru_cache

from accuracy import load_home
from command_corrector.catalog.index import HomeIndex
from command_corrector.engine.core import Engine
from command_corrector.languages import load_pack


@lru_cache
def engine_for(language: str, allow_sensitive: bool = False) -> Engine:
    index = HomeIndex(load_home(language), load_pack(language))
    return Engine(index, allow_sensitive=allow_sensitive)

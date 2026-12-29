"""The last known home, kept on disk for when Home Assistant is off."""

import json
import logging
import os
from pathlib import Path

from ..catalog.models import Home

_LOGGER = logging.getLogger(__name__)


class HomeCache:
    """It holds the names of a home, so only the user of the container can read it."""

    def __init__(self, data_dir: Path) -> None:
        self._folder = data_dir / "cache"
        self._path = self._folder / "home.json"

    def load(self) -> Home | None:
        try:
            return Home.from_dict(json.loads(self._path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            _LOGGER.warning("The saved picture of the home is not usable (%s)", error)
            return None

    def save(self, home: Home) -> None:
        temporary = self._path.with_suffix(".tmp")
        try:
            self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(home.to_dict(), file, ensure_ascii=False)
            temporary.replace(self._path)
        except OSError as error:
            _LOGGER.info("The picture of the home was not saved (%s)", error.strerror)

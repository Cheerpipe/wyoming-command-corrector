"""The files of the data folder: creating them, reading them and noticing changes."""

import logging
from collections.abc import Iterable
from importlib.resources import files
from pathlib import Path

from ..languages import load_pack
from .loader import UnreadableFileError, load_user_config
from .models import EMPTY, UserConfig

MAX_BYTES = 2_000_000
_LOGGER = logging.getLogger(__name__)


def template(language: str) -> str:
    """Return the explained file that is copied the first time."""
    source = files(__package__).joinpath("templates", f"{language}.yaml")
    return source.read_text(encoding="utf-8")


class UserFiles:
    """Keeps the last good version of each file.

    Changes are found by reading the content: editors replace the file instead of writing in it,
    and file system notifications do not always cross into a container.
    """

    def __init__(self, folder: Path, languages: Iterable[str]) -> None:
        self._folder = folder
        self._contents: dict[str, bytes | None] = {}
        self._failing: set[str] = set()
        self.configs: dict[str, UserConfig] = dict.fromkeys(languages, EMPTY)

    def create_missing(self) -> None:
        """Copy the explained files that are missing. It never touches one that exists."""
        for language in self.configs:
            path = self._path(language)
            try:
                with path.open("x", encoding="utf-8") as file:
                    file.write(template(language))
            except FileExistsError:
                continue
            except OSError as error:
                # It is only a convenience: a read-only folder is a valid choice.
                _LOGGER.info("%s was not created (%s); it is optional", path, error.strerror)
            else:
                _LOGGER.info("Created %s, with examples you can turn on", path)

    def refresh(self) -> set[str]:
        """Read what changed and return the languages with new contents."""
        return {language for language in self.configs if self._refresh_one(language)}

    def _path(self, language: str) -> Path:
        return self._folder / f"{language}.yaml"

    def _refresh_one(self, language: str) -> bool:
        path = self._path(language)
        try:
            with path.open("rb") as file:
                content: bytes | None = file.read(MAX_BYTES + 1)
        except FileNotFoundError:
            content = None
        except OSError as error:
            if language not in self._failing:
                _LOGGER.warning("%s cannot be read (%s)", path, error.strerror)
                self._failing.add(language)
            return False
        self._failing.discard(language)
        if language in self._contents and self._contents[language] == content:
            return False
        first = language not in self._contents
        self._contents[language] = content
        try:
            if content is not None and len(content) > MAX_BYTES:
                raise UnreadableFileError("it is too big")
            text = (content or b"").decode("utf-8-sig")
            config, problems = load_user_config(text, load_pack(language))
        except (UnreadableFileError, UnicodeDecodeError) as error:
            _LOGGER.warning(
                "%s cannot be read, so %s: %s",
                path,
                "it is ignored" if first else "the previous version stays in use",
                error,
            )
            return False
        for problem in problems:
            _LOGGER.warning("%s, %s", path, problem)
        if config == self.configs[language]:
            return False
        self.configs[language] = config
        _LOGGER.info("%s %s", path, "loaded" if first else "loaded again")
        return True

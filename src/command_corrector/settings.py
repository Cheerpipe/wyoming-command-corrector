"""The environment variables, checked all at once so nobody has to fix them one by one."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from .addresses import DEFAULT_URI, normalize_hass, normalize_wyoming
from .languages import AVAILABLE
from .logs import LEVELS, OFF

_TRUE = {"true", "yes", "1", "on"}
_FALSE = {"false", "no", "0", "off", ""}


class Mode(StrEnum):
    CORRECT = "correct"
    OBSERVE = "observe"
    OFF = "off"


class SettingsError(ValueError):
    """One or more variables are missing or wrong."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass(frozen=True, slots=True)
class Settings:
    stt_uri: str
    hass_uri: str
    hass_token: str = field(repr=False)
    uri: str = DEFAULT_URI
    languages: tuple[str, ...] = AVAILABLE
    mode: Mode = Mode.CORRECT
    max_delay_ms: int = 500
    send_names_to_stt: bool = False
    max_stt_names: int = 200
    phrases: tuple[str, ...] = ()
    allow_sensitive_actions: bool = False
    hass_sentences_dir: Path | None = None
    data_dir: Path = Path("/data")
    log_level: str = "info"
    log_file_level: str = OFF
    llm_log: bool = False


def load_settings(environment: Mapping[str, str]) -> Settings:
    """Read the variables. An empty one counts as not set. Raises `SettingsError`."""
    values = {name: value.strip() for name, value in environment.items() if value.strip()}
    problems: list[str] = []

    def flag(name: str) -> bool:
        text = values.get(name, "").lower()
        if text not in _TRUE | _FALSE:
            problems.append(f"{name} should be true or false, not {text!r}.")
        return text in _TRUE

    def number(name: str, default: int, low: int, high: int) -> int:
        text = values.get(name, str(default))
        if not text.isdecimal() or not low <= int(text) <= high:
            problems.append(f"{name} should be a number from {low} to {high}, not {text!r}.")
            return default
        return int(text)

    def one_of[Choice: str](name: str, choices: tuple[Choice, ...], default: Choice) -> Choice:
        text = values.get(name, default).lower()
        for choice in choices:
            if choice.lower() == text:
                return choice
        options = ", ".join(choice.lower() for choice in choices)
        problems.append(f"{name} should be one of {options}, not {text!r}.")
        return default

    def address(name: str, normalize: Callable[[str], str], missing: str) -> str:
        text = values.get(name)
        if text is None:
            problems.append(missing)
            return ""
        try:
            return normalize(text)
        except ValueError as error:
            problems.append(f"{name}: {error}")
            return ""

    languages = tuple(
        dict.fromkeys(
            re.split(r"[-_]", item)[0].lower()
            for item in re.split(r"[,\s]+", values.get("LANGUAGES", ",".join(AVAILABLE)))
            if item
        )
    )
    if unknown := [language for language in languages if language not in AVAILABLE]:
        problems.append(
            f"LANGUAGES: {', '.join(unknown)} is not supported yet. "
            f"You can use {' and '.join(AVAILABLE)}."
        )
    sentences_dir = values.get("HASS_SENTENCES_DIR")
    settings = Settings(
        stt_uri=address(
            "STT_URI",
            normalize_wyoming,
            "STT_URI is missing. It is the address of your speech-to-text, "
            "for example tcp://192.168.1.20:10300.",
        ),
        hass_uri=address(
            "HASS_URI",
            normalize_hass,
            "HASS_URI is missing. It is the address of Home Assistant, "
            "for example http://homeassistant.local:8123.",
        ),
        hass_token=_token(values, problems),
        uri=address("URI", normalize_wyoming, "") if "URI" in values else DEFAULT_URI,
        languages=languages,
        mode=one_of("MODE", tuple(Mode), Mode.CORRECT),
        max_delay_ms=number("MAX_DELAY_MS", 500, 10, 5000),
        send_names_to_stt=flag("SEND_NAMES_TO_STT"),
        max_stt_names=number("MAX_STT_NAMES", 200, 1, 5000),
        phrases=tuple(
            dict.fromkeys(p.strip() for p in values.get("PHRASES", "").split(",") if p.strip())
        ),
        allow_sensitive_actions=flag("ALLOW_SENSITIVE_ACTIONS"),
        hass_sentences_dir=Path(sentences_dir) if sentences_dir else None,
        data_dir=Path(values.get("DATA_DIR", "/data")),
        log_level=one_of("LOG_LEVEL", tuple(LEVELS), "info"),
        log_file_level=one_of("LOG_FILE_LEVEL", (OFF, *LEVELS), OFF),
        llm_log=flag("LLM_LOG"),
    )
    if problems:
        raise SettingsError(problems)
    return settings


def _token(values: Mapping[str, str], problems: list[str]) -> str:
    if path := values.get("HASS_TOKEN_FILE"):
        try:
            token = Path(path).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as error:
            reason = error.strerror if isinstance(error, OSError) else "it is not a text file"
            problems.append(f"HASS_TOKEN_FILE: {path} cannot be read ({reason}).")
            return ""
        if not token:
            problems.append(f"HASS_TOKEN_FILE: {path} is empty.")
        return token
    if token := values.get("HASS_TOKEN", ""):
        return token
    problems.append(
        "The Home Assistant token is missing. Save it in a file and give its path in "
        "HASS_TOKEN_FILE. You can create one in your Home Assistant profile, under Security."
    )
    return ""

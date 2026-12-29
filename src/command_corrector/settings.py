"""The environment variables, checked all at once so nobody has to fix them one by one."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit

from .languages import AVAILABLE

DEFAULT_URI = "tcp://0.0.0.0:10310"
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
    allow_sensitive_actions: bool = False
    hass_sentences_dir: Path | None = None
    data_dir: Path = Path("/data")
    log_level: str = "INFO"
    log_transcripts: bool = False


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
        allow_sensitive_actions=flag("ALLOW_SENSITIVE_ACTIONS"),
        hass_sentences_dir=Path(sentences_dir) if sentences_dir else None,
        data_dir=Path(values.get("DATA_DIR", "/data")),
        log_level=one_of("LOG_LEVEL", ("DEBUG", "INFO", "WARNING", "ERROR"), "INFO"),
        log_transcripts=flag("LOG_TRANSCRIPTS"),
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


def normalize_hass(text: str) -> str:
    """Accept the address as it appears in the browser and return the WebSocket one."""
    if "://" not in text:
        text = f"http://{text}"
    parts = urlsplit(text)
    scheme = {"http": "ws", "https": "wss", "ws": "ws", "wss": "wss"}.get(parts.scheme)
    if scheme is None or not parts.hostname:
        raise ValueError("it should look like http://homeassistant.local:8123.")
    _check_port(parts.port if _has_valid_port(text) else -1)
    host = parts.netloc.rpartition("@")[2]
    return f"{scheme}://{host}/api/websocket"


def normalize_wyoming(text: str) -> str:
    """Accept `host:port` and return a Wyoming address."""
    if "://" not in text:
        text = f"tcp://{text}"
    parts = urlsplit(text)
    if parts.scheme == "unix" and parts.path:
        return text
    if parts.scheme != "tcp" or not parts.hostname:
        raise ValueError("it should look like tcp://192.168.1.20:10300.")
    port = parts.port if _has_valid_port(text) else -1
    if port is None:
        raise ValueError("the port is missing. It should look like tcp://192.168.1.20:10300.")
    _check_port(port)
    return f"tcp://{parts.netloc}"


def _has_valid_port(text: str) -> bool:
    try:
        _ = urlsplit(text).port
    except ValueError:
        return False
    return True


def _check_port(port: int | None) -> None:
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("the port should be a number from 1 to 65535.")

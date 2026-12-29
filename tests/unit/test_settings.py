import errno
import socket
from pathlib import Path

import pytest

from command_corrector.addresses import normalize_hass, normalize_wyoming
from command_corrector.problems import in_words
from command_corrector.settings import (
    Mode,
    Settings,
    SettingsError,
    load_settings,
)

MINIMUM = {
    "STT_URI": "tcp://stt:10300",
    "HASS_URI": "http://homeassistant.local:8123",
    "HASS_TOKEN": "secret",
}


def test_the_minimum_is_enough() -> None:
    settings = load_settings(MINIMUM | {"MODE": "", "LANGUAGES": " "})
    assert settings == Settings(
        "tcp://stt:10300", "ws://homeassistant.local:8123/api/websocket", "secret"
    )
    assert "secret" not in repr(settings)


def test_every_problem_is_told_at_once() -> None:
    with pytest.raises(SettingsError) as error:
        load_settings(
            {
                "MODE": "maybe",
                "MAX_DELAY_MS": "fast",
                "LANGUAGES": "es,fr",
                "SEND_NAMES_TO_STT": "perhaps",
                "HASS_URI": "ftp://x",
            }
        )
    text = str(error.value)
    for name in ("STT_URI", "HASS_URI", "token", "MODE", "MAX_DELAY_MS", "fr ", "SEND_NAMES"):
        assert name in text


def test_phrases() -> None:
    settings = load_settings(MINIMUM | {"PHRASES": " feed Pickles, ,modo cine,feed Pickles"})
    assert settings.phrases == ("feed Pickles", "modo cine")


def test_token_file(tmp_path: Path) -> None:
    file = tmp_path / "token"
    file.write_text("  from-file\n")
    assert load_settings(MINIMUM | {"HASS_TOKEN_FILE": str(file)}).hass_token == "from-file"
    file.write_text("\n")
    with pytest.raises(SettingsError, match="empty"):
        load_settings(MINIMUM | {"HASS_TOKEN_FILE": str(file)})
    with pytest.raises(SettingsError, match="cannot be read"):
        load_settings(MINIMUM | {"HASS_TOKEN_FILE": str(tmp_path / "nothing")})


def test_values_are_read() -> None:
    settings = load_settings(
        MINIMUM
        | {
            "MODE": "Observe",
            "LANGUAGES": "es-CL, en_US",
            "ALLOW_SENSITIVE_ACTIONS": "TRUE",
            "LOG_LEVEL": "Verbose",
            "LOG_FILE_LEVEL": "debug",
        }
    )
    assert settings.mode is Mode.OBSERVE
    assert settings.languages == ("es", "en")
    assert settings.allow_sensitive_actions
    assert settings.log_level == "verbose"
    assert settings.log_file_level == "debug"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("homeassistant.local:8123", "ws://homeassistant.local:8123/api/websocket"),
        ("http://192.168.1.10:8123/", "ws://192.168.1.10:8123/api/websocket"),
        ("https://home.example.org/lovelace/0", "wss://home.example.org/api/websocket"),
        ("ws://ha:8123/api/websocket", "ws://ha:8123/api/websocket"),
        ("http://[fd00::1]:8123", "ws://[fd00::1]:8123/api/websocket"),
    ],
)
def test_home_assistant_addresses(text: str, expected: str) -> None:
    assert normalize_hass(text) == expected


@pytest.mark.parametrize("text", ["", "http://", "ftp://ha", "http://ha:port", "http://ha:99999"])
def test_wrong_home_assistant_addresses(text: str) -> None:
    with pytest.raises(ValueError, match=r"port|look like"):
        normalize_hass(text)


def test_wyoming_addresses() -> None:
    assert normalize_wyoming("stt:10300") == "tcp://stt:10300"
    assert normalize_wyoming("tcp://stt:10300/") == "tcp://stt:10300"
    assert normalize_wyoming("unix:///run/stt.sock") == "unix:///run/stt.sock"
    for wrong in ("stt", "http://stt:10300", "tcp://stt:x"):
        with pytest.raises(ValueError, match=r"port|look like"):
            normalize_wyoming(wrong)


def test_network_errors_in_words() -> None:
    assert in_words(OSError(errno.ECONNREFUSED, "Connect call failed")) == "connection refused"
    assert "name" in in_words(socket.gaierror(8, "nodename nor servname provided"))
    assert "too long" in in_words(TimeoutError())
    assert in_words(ValueError()) == "no answer"

"""Addresses as people write them, turned into the ones the program uses."""

from urllib.parse import urlsplit

DEFAULT_URI = "tcp://0.0.0.0:10310"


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

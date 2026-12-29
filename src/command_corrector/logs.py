"""Logging that never shows the token."""

import logging
import sys


class _Hiding(logging.Formatter):
    def __init__(self, secret: str) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
        self._secret = secret

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        return text.replace(self._secret, "<token>") if self._secret else text


def set_up_logging(level: str, secret: str) -> None:
    """Write to standard output, hiding the token wherever it may appear, also in errors."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_Hiding(secret))
    logging.basicConfig(level=level, handlers=[handler], force=True)

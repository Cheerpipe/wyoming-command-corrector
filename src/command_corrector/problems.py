"""Network errors in words that someone can use."""

import os
import socket


def in_words(error: BaseException) -> str:
    """Describe an error without class names, numbers or the details of a library."""
    cause = getattr(error, "os_error", None) or error  # aiohttp keeps the real one inside
    if isinstance(cause, socket.gaierror):
        return "that name does not exist in the network"
    if isinstance(cause, TimeoutError):
        return "it took too long to answer"
    if isinstance(cause, OSError) and cause.errno:
        return os.strerror(cause.errno).lower()
    return str(error) or "no answer"

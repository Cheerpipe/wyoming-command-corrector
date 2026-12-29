"""Wyoming proxy that corrects speech-to-text mistakes in Home Assistant commands."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("wyoming-command-corrector")
except PackageNotFoundError:  # pragma: no cover - only when run without installing
    __version__ = "0.0.0"

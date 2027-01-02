"""The logs, from the same messages: one to read on the console and the ones to analyze, in files.

Each has its own level. What people say at home is only written at `verbose` or below, and the
token never is.
"""

import json
import logging
import os
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from io import BufferedWriter, FileIO, TextIOWrapper
from logging.handlers import QueueHandler, QueueListener, RotatingFileHandler
from pathlib import Path
from queue import SimpleQueue
from typing import Any

VERBOSE = 15  # the sentences and every step, without the noise of the libraries in DEBUG
LEVELS = {
    "debug": logging.DEBUG,
    "verbose": VERBOSE,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}
OFF = "off"
LOG_FILE = Path("logs", "command-corrector.jsonl")  # inside the data folder
LLM_FILE = LOG_FILE.with_name("llm.jsonl")  # only what a language model answered
LLM_EVENT = "llm"
MAX_BYTES, OLD_FILES = 5_000_000, 5  # about 30 MB, which are many thousands of sentences
_LOGGER = logging.getLogger(__name__)
logging.addLevelName(VERBOSE, "VERBOSE")


@dataclass(frozen=True, slots=True)
class Details:
    """What goes with a message. `facts` never reveal what was said; `private` does."""

    facts: Mapping[str, Any]
    private: Mapping[str, Any] = field(default_factory=dict)
    lines: Sequence[str] = ()  # the private part, for people

    def __call__(self) -> dict[str, Any]:
        """Return it as `logging` wants it: log(..., extra=details())."""
        return {"details": self}


class _Hiding(logging.Formatter):
    """Hides the token wherever it may appear, also in errors."""

    def __init__(self, secret: str, *, private: bool) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
        self._secret = secret
        self._private = private

    def format(self, record: logging.LogRecord) -> str:
        text = self._write(record, getattr(record, "details", None))
        return text.replace(self._secret, "<token>") if self._secret else text

    def _write(self, record: logging.LogRecord, details: Details | None) -> str:
        raise NotImplementedError


class _ForPeople(_Hiding):
    def _write(self, record: logging.LogRecord, details: Details | None) -> str:
        text = super(_Hiding, self).format(record)
        return "\n".join([text, *details.lines]) if details and self._private else text


class _ForPrograms(_Hiding):
    """One JSON object per line."""

    def _write(self, record: logging.LogRecord, details: Details | None) -> str:
        moment = datetime.fromtimestamp(record.created).astimezone()
        entry: dict[str, Any] = {
            "time": moment.isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name.removeprefix("command_corrector."),
            "message": record.getMessage(),
        }
        if details is not None:
            entry |= details.facts
            if self._private:
                entry |= details.private
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


class _File(RotatingFileHandler):
    """Only its owner can read it. If it cannot be written, it says so once and nothing else."""

    _complained = False

    def _open(self) -> TextIOWrapper:
        handle = os.open(self.baseFilename, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        return TextIOWrapper(BufferedWriter(FileIO(handle, "a")), encoding="utf-8")

    def handleError(self, record: logging.LogRecord) -> None:  # noqa: N802 - name of logging
        if not self._complained:
            self._complained = True
            sys.stdout.write(f"The log file cannot be written: {sys.exception()}\n")


class _Queue(QueueHandler):
    def prepare(self, record: logging.LogRecord) -> logging.LogRecord:
        """Leave the message as it is: it does not go to another process."""
        return record


def _for_llm(record: logging.LogRecord) -> bool:
    details: Details | None = getattr(record, "details", None)
    return details is not None and details.facts.get("event") == LLM_EVENT


@contextmanager
def logging_to(
    level: str,
    secret: str,
    file: Path | None = None,
    file_level: str = OFF,
    llm_file: Path | None = None,
) -> Iterator[None]:
    """Write to the console and, if they are wanted, to the files until the end of the block."""
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(LEVELS[level])
    console.setFormatter(_ForPeople(secret, private=LEVELS[level] <= VERBOSE))
    handlers: list[logging.Handler] = [console]
    writers: list[_File] = []
    problem = None
    try:
        if file is not None and file_level != OFF:
            writers.append(_file(file, LEVELS[file_level], secret))
        if llm_file is not None:
            writers.append(_file(llm_file, VERBOSE, secret))
            writers[-1].addFilter(_for_llm)
    except OSError as error:
        problem = error
    listener = None
    if writers:
        # A slow disk must not delay a sentence, so another thread does the writing.
        queue: SimpleQueue[logging.LogRecord] = SimpleQueue()
        listener = QueueListener(queue, *writers, respect_handler_level=True)
        listener.start()
        waiting = _Queue(queue)
        waiting.setLevel(min(writer.level for writer in writers))
        handlers.append(waiting)
    logging.basicConfig(level=min(h.level for h in handlers), handlers=handlers, force=True)
    if problem is not None:
        _LOGGER.warning("The log file cannot be created, so there is only this log: %s", problem)
    try:
        yield
    finally:
        if listener is not None:
            listener.stop()
        for writer in writers:
            writer.close()


def _file(path: Path, level: int, secret: str) -> _File:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    writer = _File(path, maxBytes=MAX_BYTES, backupCount=OLD_FILES, encoding="utf-8")
    writer.setLevel(level)
    writer.setFormatter(_ForPrograms(secret, private=level <= VERBOSE))
    return writer

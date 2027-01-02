"""The console and the file are independent, and private things go only where they are wanted."""

import json
import logging
import os
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from command_corrector import logs
from command_corrector.logs import LLM_EVENT, Details, logging_to

SECRET = "a-long-token"
DETAILS = Details({"event": "sentence", "took_ms": 9.5}, {"heard": "ensiende"}, ["  in:  ensiende"])


@pytest.fixture(autouse=True)
def the_rest_of_the_tests_keep_their_log(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    root = logging.getLogger()
    level = root.level
    monkeypatch.setattr(root, "handlers", [])
    yield
    root.setLevel(level)


def write() -> None:
    logger = logging.getLogger("command_corrector.test")
    logger.debug("noise")
    logger.info("Corrected", extra=DETAILS())
    try:
        raise ValueError(f"bad {SECRET}")
    except ValueError:
        logger.exception("It failed with %s", SECRET)


def entries(file: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]


def test_each_one_has_its_level(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "logs" / "log.jsonl"
    with logging_to("info", SECRET, file, "verbose"):
        write()
    console = capsys.readouterr().out
    corrected, failed = entries(file)
    assert "Corrected" in console
    assert "ensiende" not in console
    assert corrected["event"] == "sentence"
    assert corrected["took_ms"] == 9.5
    assert corrected["heard"] == "ensiende"
    assert corrected["logger"] == "test"
    assert "+" in corrected["time"][10:] or "-" in corrected["time"][10:]
    assert "ValueError" in failed["error"]
    assert SECRET not in console + file.read_text()
    assert stat.S_IMODE(file.stat().st_mode) == 0o600

    file.unlink()
    with logging_to("verbose", SECRET, file, "info"):
        write()
    assert "  in:  ensiende" in capsys.readouterr().out
    assert "ensiende" not in file.read_text()

    with logging_to("error", SECRET, file, "debug"):
        write()
    assert "Corrected" not in capsys.readouterr().out
    assert "noise" in file.read_text()


def test_there_is_no_file_unless_it_is_asked_for(tmp_path: Path) -> None:
    with logging_to("info", SECRET, tmp_path / "logs" / "log.jsonl"):
        write()
    assert not list(tmp_path.iterdir())


def test_what_the_model_answers_has_its_own_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def write_both() -> None:
        write()
        answer = Details({"event": LLM_EVENT}, {"heard": "cuéntame un chiste"})
        logging.getLogger("x").info("Answered", extra=answer())

    file, llm = tmp_path / "log.jsonl", tmp_path / "llm.jsonl"
    with logging_to("info", SECRET, file, "info", llm):
        write_both()
    (entry,) = entries(llm)
    assert entry["heard"] == "cuéntame un chiste"
    assert stat.S_IMODE(llm.stat().st_mode) == 0o600
    assert "chiste" not in capsys.readouterr().out + file.read_text()

    file.unlink()
    with logging_to("error", SECRET, file, "off", llm):
        write_both()
    assert len(entries(llm)) == 2
    assert not file.exists()


def test_old_files_are_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logs, "MAX_BYTES", 1000)
    monkeypatch.setattr(logs, "OLD_FILES", 2)
    file = tmp_path / "log.jsonl"
    with logging_to("error", SECRET, file, "verbose"):
        for _ in range(50):
            logging.getLogger("x").info("Corrected", extra=DETAILS())
    kept = sorted(tmp_path.iterdir())
    assert [path.name for path in kept] == ["log.jsonl", "log.jsonl.1", "log.jsonl.2"]
    assert all(path.stat().st_size <= 1000 for path in kept)
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in kept)
    assert all(entries(path) for path in kept)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_a_file_that_cannot_be_written_is_not_a_problem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tmp_path.chmod(0o500)
    with logging_to("info", SECRET, tmp_path / "logs" / "log.jsonl", "verbose"):
        write()
    tmp_path.chmod(0o700)
    console = capsys.readouterr().out
    assert "cannot be created" in console
    assert "Corrected" in console


def test_a_full_disk_is_told_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: object) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(logs._File, "shouldRollover", full)
    with logging_to("info", SECRET, tmp_path / "log.jsonl", "verbose"):
        write()
    console = capsys.readouterr().out
    assert console.count("cannot be written: No space left") == 1
    assert "Corrected" in console

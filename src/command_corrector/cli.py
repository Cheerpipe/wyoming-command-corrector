"""The command line: run the proxy, check the connections, try a sentence or report health."""

import argparse
import asyncio
import logging
import os
import signal
import sys
from collections.abc import Sequence
from importlib.metadata import version

from .checks import check, explain
from .hass.answers import AnswerLog
from .hass.client import HassClient
from .hass.monitor import HomeMonitor
from .logs import LEVELS, LLM_FILE, LOG_FILE, VERBOSE, Details, logging_to
from .service import CorrectionService
from .settings import Mode, Settings, SettingsError, load_settings
from .wyoming.server import ProxyServer

EXIT_SETTINGS = 2
_LOGGER = logging.getLogger(__name__)


async def run(settings: Settings) -> None:
    """Work until someone asks to stop. Without Home Assistant it still transcribes."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for number in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(number, stop.set)

    service = CorrectionService(settings)
    service.answers = AnswerLog() if settings.llm_log else None
    monitor = HomeMonitor(
        lambda: HassClient(settings.hass_uri, settings.hass_token),
        service.update_home,
        answers=service.answers,
    )
    service.interpreter = monitor
    if settings.send_names_to_stt:
        _LOGGER.warning(
            "SEND_NAMES_TO_STT is on: the names of your devices and areas, and the sentences of "
            "your automations, are sent to your speech-to-text. If it runs in the cloud, they "
            "leave your home"
        )
    where = {"LOG_LEVEL": settings.log_level, "LOG_FILE_LEVEL": settings.log_file_level}
    for option, level in where.items():
        if LEVELS.get(level, logging.INFO) <= VERBOSE:
            _LOGGER.warning("%s is %s: everything that is said is written there", option, level)
    if settings.llm_log:
        _LOGGER.warning("LLM_LOG is on: what a language model answers is written in %s", LLM_FILE)
    if settings.mode is not Mode.CORRECT:
        _LOGGER.warning("MODE is %s: the text always goes out as it came", settings.mode)

    async with ProxyServer(
        settings.uri, settings.stt_uri, service.correct, service.vocabulary_for_stt
    ):
        background: list[asyncio.Task[None]] = []
        if settings.mode is not Mode.OFF:
            await service.start()
            background = [
                asyncio.create_task(monitor.run()),
                asyncio.create_task(service.watch_files()),
            ]
        for task in background:
            task.add_done_callback(_report)
        await stop.wait()
        _LOGGER.info("Stopping")
        for task in background:
            task.cancel()
        await asyncio.gather(*background, return_exceptions=True)


def _report(task: asyncio.Task[None]) -> None:
    """Without this, a background task that fails would do it in silence."""
    if not task.cancelled() and (error := task.exception()):
        _LOGGER.error("A background task ended, restart the container", exc_info=error)


def main(arguments: Sequence[str] | None = None) -> int:
    number = version("wyoming-command-corrector")
    parser = argparse.ArgumentParser(prog="command-corrector", description=__doc__)
    parser.add_argument("--version", action="version", version=number)
    commands = parser.add_subparsers(dest="command", title="commands")
    commands.add_parser("run", help="start the proxy (this is what the container does)")
    commands.add_parser("health", help="tell whether the proxy answers")
    checking = commands.add_parser("check", help="try the connections and explain what fails")
    checking.add_argument(
        "what", nargs="?", choices=("all", "address", "hass", "stt"), default="all"
    )
    checking.add_argument(
        "--language", action="store_true", help="only print the language of Home Assistant"
    )
    explaining = commands.add_parser("explain", help="show what would happen with a sentence")
    explaining.add_argument("text", help="the sentence, between quotes")
    explaining.add_argument("--language", help="es or en; by default, the one of Home Assistant")
    options = parser.parse_args(arguments)

    environment = dict(os.environ)
    if options.command == "check" and options.what != "all":
        # The other half may not have been answered yet: this is how `setup` goes step by step.
        if options.what != "stt":
            environment["STT_URI"] = "tcp://not-used:1"
        if options.what != "hass":
            environment |= {"HASS_TOKEN": "x", "HASS_TOKEN_FILE": ""}
        if options.what == "stt":
            environment["HASS_URI"] = "http://not-used:1"
    try:
        settings = load_settings(environment)
    except SettingsError as error:
        print("The configuration is not complete:", file=sys.stderr)
        for problem in error.problems:
            print(f"  - {problem}", file=sys.stderr)
        print("Correct it in your .env file, or run ./setup again.", file=sys.stderr)
        return EXIT_SETTINGS

    if options.command == "check":
        return asyncio.run(check(settings, options.what, only_language=options.language))
    if options.command == "explain":
        with logging_to("warning", settings.hass_token):
            return asyncio.run(explain(settings, options.text, options.language))
    with logging_to(
        settings.log_level,
        settings.hass_token,
        settings.data_dir / LOG_FILE,
        settings.log_file_level,
        settings.data_dir / LLM_FILE if settings.llm_log else None,
    ):
        _LOGGER.info("Starting version %s", number, extra=_started(settings, number)())
        try:
            asyncio.run(run(settings))
        except OSError as error:
            _LOGGER.error("It cannot listen on %s: %s", settings.uri, error.strerror or error)
            return 1
    return 0


def _started(settings: Settings, number: str) -> Details:
    """Without the conditions, nobody could understand the rest of the log later."""
    return Details(
        {
            "event": "start",
            "version": number,
            "mode": settings.mode,
            "languages": settings.languages,
            "max_delay_ms": settings.max_delay_ms,
            "allow_sensitive_actions": settings.allow_sensitive_actions,
            "send_names_to_stt": settings.send_names_to_stt,
        }
    )

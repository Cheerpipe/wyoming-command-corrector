"""The command line: run the proxy, check the connections, try a sentence or report health."""

import argparse
import asyncio
import logging
import os
import signal
import sys
from collections.abc import Sequence
from importlib.metadata import version

from .checks import check, explain, is_healthy
from .hass.client import HassClient
from .hass.monitor import HomeMonitor
from .logs import set_up_logging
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
    monitor = HomeMonitor(
        lambda: HassClient(settings.hass_uri, settings.hass_token), service.update_home
    )
    service.interpreter = monitor
    names = None
    if settings.send_names_to_stt:
        _LOGGER.warning(
            "SEND_NAMES_TO_STT is on: the names of your devices and areas are sent to your "
            "speech-to-text. If it runs in the cloud, they leave your home"
        )

        def names() -> list[str]:
            return service.names_for_stt(settings.max_stt_names)

    if settings.log_transcripts:
        _LOGGER.warning("LOG_TRANSCRIPTS is on: everything that is said is written in this log")
    if settings.mode is not Mode.CORRECT:
        _LOGGER.warning("MODE is %s: the text always goes out as it came", settings.mode)

    async with ProxyServer(settings.uri, settings.stt_uri, service.correct, names):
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
    parser = argparse.ArgumentParser(prog="command-corrector", description=__doc__)
    parser.add_argument("--version", action="version", version=version("wyoming-command-corrector"))
    commands = parser.add_subparsers(dest="command", title="commands")
    commands.add_parser("run", help="start the proxy (this is what the container does)")
    commands.add_parser("health", help="tell whether the proxy answers")
    checking = commands.add_parser("check", help="try the connections and explain what fails")
    checking.add_argument("what", nargs="?", choices=("all", "hass", "stt"), default="all")
    checking.add_argument(
        "--language", action="store_true", help="only print the language of Home Assistant"
    )
    explaining = commands.add_parser("explain", help="show what would happen with a sentence")
    explaining.add_argument("text", help="the sentence, between quotes")
    explaining.add_argument("--language", help="es or en; by default, the one of Home Assistant")
    options = parser.parse_args(arguments)

    environment = dict(os.environ)
    if options.command == "health":
        return 0 if asyncio.run(is_healthy(environment.get("URI", ""))) else 1
    if options.command == "check" and options.what != "all":
        # The other half may not have been answered yet: this is how `setup` goes step by step.
        environment |= (
            {"STT_URI": "tcp://not-used:1"}
            if options.what == "hass"
            else {"HASS_URI": "http://not-used:1", "HASS_TOKEN": "x", "HASS_TOKEN_FILE": ""}
        )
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
        set_up_logging("WARNING", settings.hass_token)
        return asyncio.run(explain(settings, options.text, options.language))
    set_up_logging(settings.log_level, settings.hass_token)
    try:
        asyncio.run(run(settings))
    except OSError as error:
        _LOGGER.error("It cannot listen on %s: %s", settings.uri, error.strerror or error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

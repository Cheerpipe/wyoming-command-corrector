"""Keeping the connection open and the picture of the home up to date."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence

from ..catalog.models import Home
from ..understanding import Understanding
from .answers import AnswerLog
from .client import (
    HassClient,
    HassError,
    NotAllowedError,
    TokenRejectedError,
    UnreachableError,
)
from .snapshot import read_home

CHANGES = (
    "entity_registry_updated",
    "device_registry_updated",
    "area_registry_updated",
    "floor_registry_updated",
    "automation_reloaded",
)
_LOGGER = logging.getLogger(__name__)


class HomeMonitor:
    """Reads the home when it connects, when something changes and every now and then."""

    def __init__(
        self,
        connect: Callable[[], HassClient],
        on_home: Callable[[Home], Awaitable[None]],
        *,
        answers: AnswerLog | None = None,
        quiet_seconds: float = 3,
        full_read_seconds: float = 15 * 60,
        longest_wait: float = 60,
    ) -> None:
        self._connect = connect
        self._on_home = on_home
        self._answers = answers
        self._quiet = quiet_seconds
        self._full_read = full_read_seconds
        self._longest_wait = longest_wait
        self._client: HassClient | None = None
        self._changed = asyncio.Event()
        self._last: Home | None = None

    @property
    def connected(self) -> bool:
        return self._client is not None

    async def interpret(
        self, sentences: Sequence[str], language: str
    ) -> list[Understanding | None] | None:
        """Ask Home Assistant, or return None when it cannot be asked."""
        if self._client is None:
            return None
        try:
            return await self._client.interpret(sentences, language)
        except HassError as error:
            _LOGGER.debug("Home Assistant did not answer: %s", error)
            return None

    async def run(self) -> None:
        """Stay connected for as long as the program runs."""
        wait = 1.0
        told = ""
        while True:
            try:
                async with self._connect() as client:
                    _LOGGER.info("Connected to Home Assistant %s", client.version)
                    told, wait = "", 1.0
                    await self._follow(client)
                    _LOGGER.warning("The connection with Home Assistant was lost")
            except TokenRejectedError:
                # Trying again would only make Home Assistant block this address.
                _LOGGER.error(
                    "Home Assistant rejected the token, so nothing will be corrected. "
                    "Create another one, save it and restart the container"
                )
                return
            except NotAllowedError:
                message = "the user of the token has to be an administrator"
                told = self._tell(told, message)
                wait = self._longest_wait
            except HassError as error:
                told = self._tell(told, str(error))
            finally:
                self._client = None
            await asyncio.sleep(wait)
            wait = min(wait * 2, self._longest_wait)

    def _tell(self, told: str, message: str) -> str:
        """Write a problem once, not on every attempt."""
        if message != told:
            _LOGGER.warning("Home Assistant is not available: %s. It will be tried again", message)
        return message

    async def _follow(self, client: HassClient) -> None:
        await client.listen(CHANGES, lambda _: self._changed.set())
        if self._answers is not None:
            await self._answers.follow(client)
        await self._wait_until_running(client)
        while not client.closed.is_set():
            # Forget earlier changes before reading, so none that arrives meanwhile is lost.
            self._changed.clear()
            home = await read_home(client)
            self._client = client
            if home != self._last:
                await self._on_home(home)
                self._last = home
            await self._wait_for_changes(client)

    async def _wait_until_running(self, client: HassClient) -> None:
        """While it starts, half of the entities are missing."""
        told = False
        while (await client.ask("get_config")).get("state", "RUNNING") != "RUNNING":
            if not told:
                _LOGGER.info("Home Assistant is still starting")
                told = True
            await self._sleep(client, 2)

    async def _wait_for_changes(self, client: HassClient) -> None:
        closed = asyncio.ensure_future(client.closed.wait())
        changed = asyncio.ensure_future(self._changed.wait())
        try:
            await asyncio.wait(
                {closed, changed}, timeout=self._full_read, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            closed.cancel()
            changed.cancel()
        while self._changed.is_set() and not client.closed.is_set():
            # Several changes usually come together: wait until they stop.
            self._changed.clear()
            await self._sleep(client, self._quiet)

    @staticmethod
    async def _sleep(client: HassClient, seconds: float) -> None:
        try:
            async with asyncio.timeout(seconds):
                await client.closed.wait()
        except TimeoutError:
            return
        raise UnreachableError("the connection was lost")

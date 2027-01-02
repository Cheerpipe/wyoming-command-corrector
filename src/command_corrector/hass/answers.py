"""Who answered each sentence, told by Home Assistant once it has happened.

The corrector only knows whether a sentence can be understood locally. Home Assistant decides
later, and it also leaves to the language model some that it understands, such as questions. This
only listens: nothing waits for it, and a problem here never reaches a sentence.
"""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ..logs import LLM_EVENT, Details
from .client import CommandError, HassClient, HassError

LOCAL_AGENTS = frozenset({"conversation.home_assistant", "sentence_trigger"})
WAIT_SECONDS = 60  # a sentence that took longer to become a conversation is another one
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Sentence:
    at: float
    text: str
    details: Details


@dataclass(slots=True)
class _Turn:
    """What has been answered so far to one sentence."""

    sentence: _Sentence
    agent: str = ""
    answer: str = ""
    actions: list[dict[str, Any]] = field(default_factory=list)


class AnswerLog:
    """Writes down the sentences that a language model answered."""

    def __init__(self) -> None:
        self._sentences: deque[_Sentence] = deque(maxlen=50)
        self._client: HassClient | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    def expect(self, text: str, details: Details) -> None:
        """Remember a sentence that is about to go out, with all that is known of it."""
        if not text.strip():
            return
        sentence = _Sentence(time.monotonic(), text.strip(), details)
        if self._client is not None and not self._client.closed.is_set():
            self._sentences.append(sentence)
        elif details.facts.get("understood_locally") is False:
            # Nobody will tell who answers it. This is the best guess.
            _write(_Turn(sentence))

    async def follow(self, client: HassClient) -> None:
        """Listen to the conversations for as long as this connection lasts."""
        try:
            await client.follow_conversations(lambda event: self._started(client, event))
        except CommandError as error:
            _LOGGER.warning(
                "This Home Assistant does not tell who answers (%s), so LLM_LOG only has guesses",
                error,
            )
            return
        self._client = client

    def _started(self, client: HassClient, event: Mapping[str, Any]) -> None:
        """Follow a new conversation, if it is about something that was said through here."""
        if event.get("event_type") != "created":
            return
        contents = _contents((event.get("data") or {}).get("chat_log"))
        if any(c.get("role") == "user" and self._find(c) is not None for c in contents):
            task = asyncio.create_task(self._listen(client, str(event.get("conversation_id"))))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _listen(self, client: HassClient, conversation_id: str) -> None:
        conversation = _Conversation(self)
        try:
            await client.follow_conversation(conversation_id, conversation.hear)
        except HassError as error:
            _LOGGER.debug("A conversation could not be followed: %s", error)

    def _find(self, content: Mapping[str, Any]) -> _Sentence | None:
        text = str(content.get("content") or "").strip()
        oldest = time.monotonic() - WAIT_SECONDS
        return next((s for s in self._sentences if s.text == text and s.at >= oldest), None)

    def take(self, content: Mapping[str, Any]) -> _Sentence | None:
        """Return the sentence that started a turn, which cannot start another one."""
        sentence = self._find(content)
        if sentence is not None:
            self._sentences.remove(sentence)
        return sentence


class _Conversation:
    """One conversation, which may have several sentences."""

    def __init__(self, log: AnswerLog) -> None:
        self._log = log
        self._turn: _Turn | None = None

    def hear(self, event: Mapping[str, Any]) -> bool:
        """Read an event, and tell whether there may be more."""
        kind, data = event.get("event_type"), event.get("data") or {}
        if kind == "initial_state":
            for content in _contents(data):
                self._add(content)
        elif kind == "content_added":
            self._add(data.get("content") or {})
        elif kind == "deleted":
            self._finish()
        return kind != "deleted"

    def _add(self, content: Mapping[str, Any]) -> None:
        if content.get("role") == "user":
            self._finish()
            sentence = self._log.take(content)
            self._turn = None if sentence is None else _Turn(sentence)
        elif content.get("role") == "assistant" and self._turn is not None:
            turn = self._turn
            turn.agent = str(content.get("agent_id") or "")
            turn.answer = str(content.get("content") or turn.answer)
            calls = content.get("tool_calls") or []
            turn.actions += [{"name": c["tool_name"], "args": c.get("tool_args")} for c in calls]
            if not calls:  # after using a tool, there is still something to say
                self._finish()

    def _finish(self) -> None:
        turn, self._turn = self._turn, None
        if turn is not None and turn.agent and turn.agent not in LOCAL_AGENTS:
            _write(turn)


def _contents(chat_log: Any) -> list[Mapping[str, Any]]:
    return list((chat_log or {}).get("content") or [])


def _write(turn: _Turn) -> None:
    """Add the answer to what was already known of the sentence."""
    known, took = turn.sentence.details, None
    summary = "Probably for a language model, Home Assistant cannot tell now"
    lines = [f"  sent:   {turn.sentence.text!r}"]
    if turn.agent:
        took = round((time.monotonic() - turn.sentence.at) * 1000)
        summary = f"Answered by {turn.agent}, {took} ms"
        lines += [f"  action: {action['name']} {action['args']}" for action in turn.actions]
        lines.append(f"  answer: {turn.answer!r}")
    details = Details(
        {
            **known.facts,
            "event": LLM_EVENT,
            "answered_by": turn.agent or None,
            "answer_ms": took,
        },
        {**known.private, "actions": turn.actions, "answer": turn.answer or None},
        lines,
    )
    _LOGGER.info("%s", summary, extra=details())

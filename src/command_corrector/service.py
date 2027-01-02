"""One correction from beginning to end, always within its time limit."""

import asyncio
import logging
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Protocol

import yaml

from .catalog.index import HomeIndex
from .catalog.models import Home
from .catalog.phrases import phrases_of
from .engine.core import Engine
from .engine.decision import CheckKind, Decision, Outcome, unchanged
from .grammar import LocalGrammar
from .hass.answers import AnswerLog
from .hass.cache import HomeCache
from .languages import load_pack
from .logs import VERBOSE, Details
from .pipeline import confirms, opens_something
from .plain_yaml import load
from .settings import Mode, Settings
from .understanding import Source, Understanding, what_it_does
from .user_config.files import UserFiles

OFFLINE_SCORE = 0.92  # without Home Assistant to confirm, only what is almost certain
MAX_WORDS = 40  # nobody gives an order this long
WARM_UP = "command corrector"  # it means nothing, so every sentence of the grammar is tried
MAX_AUTOMATION_PHRASES = 200
FILES_EVERY = 5.0  # seconds between looks at the user's files
_LOGGER = logging.getLogger(__name__)


class Interpreter(Protocol):
    """Whoever can say what Home Assistant would do with a sentence."""

    async def interpret(
        self, sentences: Sequence[str], language: str
    ) -> list[Understanding | None] | None: ...


@dataclass(frozen=True, slots=True)
class _Ready:
    """Everything prepared for one language. It is replaced as a whole."""

    home: Home
    engine: Engine
    grammar: LocalGrammar
    names: tuple[str, ...]
    phrases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Step:
    at: float  # milliseconds since the sentence arrived
    what: str


class CorrectionService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._files = UserFiles(settings.data_dir, settings.languages)
        self._cache = HomeCache(settings.data_dir)
        self._custom_seen: object = None
        self._home: Home | None = None
        self._ready: dict[str, _Ready] = {}
        self._building = asyncio.Lock()
        self.interpreter: Interpreter | None = None
        self.answers: AnswerLog | None = None

    # ---------------------------------------------------------------- what is known of the home

    async def start(self) -> None:
        """Prepare what can be prepared without Home Assistant."""
        await asyncio.to_thread(self._files.create_missing)
        await self.load_files()
        home = await asyncio.to_thread(self._cache.load)
        if home is not None:
            _LOGGER.info("Using the last known home until Home Assistant answers")
            await self.use(home)

    async def load_files(self) -> None:
        """Read the user's files, if there are any."""
        await asyncio.to_thread(self._files.refresh)

    async def update_home(self, home: Home) -> None:
        """Use a new picture of the home. Until it is ready, the previous one stays in use."""
        await self.use(home)
        await asyncio.to_thread(self._cache.save, home)
        _LOGGER.info(
            "The home was read: %d entities, %d areas, %d automation sentences",
            len(home.entities),
            len(home.areas),
            len(home.triggers),
            extra=Details({"event": "home", "entities": len(home.entities)})(),
        )

    async def watch_files(self, every: float = FILES_EVERY) -> None:
        """Apply the changes in the user's files as soon as they are saved."""
        while True:
            await asyncio.sleep(every)
            changed = await asyncio.to_thread(self._files.refresh)
            custom = await asyncio.to_thread(self._custom_signature)
            if (changed or custom != self._custom_seen) and self._home is not None:
                await self.use(self._home)

    async def use(self, home: Home) -> None:
        """Prepare everything for a home, and change to it all at once."""
        async with self._building:
            # Building the indexes of a big home takes longer than a correction may wait.
            ready = await asyncio.to_thread(self._build, home)
            self._home, self._ready = home, ready

    def _build(self, home: Home) -> dict[str, _Ready]:
        self._custom_seen = self._custom_signature()
        ready = {}
        phrases = tuple(phrases_of(home.triggers))
        for language in self._settings.languages:
            config = self._files.configs[language]
            pack = load_pack(language).with_synonyms(config.actions, config.types)
            custom = self._custom_sentences(language)
            index = HomeIndex(home, pack, config, custom)
            for warning in index.warnings:
                _LOGGER.warning("%s: %s", language, warning)
            engine = Engine(index, config, allow_sensitive=self._settings.allow_sensitive_actions)
            names = dict.fromkeys(
                [name for entity in home.entities for name in entity.names]
                + [name for area in home.areas for name in area.names]
                + [name for floor in home.floors for name in floor.names]
            )
            grammar = LocalGrammar(language, home, custom)
            # Both leave work for the first time they are used. Do it now, so nobody waits for it.
            grammar.understand(WARM_UP)
            grammar.understand(WARM_UP, in_a_room=True)
            engine.correct(WARM_UP)
            ready[language] = _Ready(home, engine, grammar, tuple(names), phrases)
        return ready

    def _custom_files(self, language: str) -> list[Path]:
        folder = self._settings.hass_sentences_dir
        return sorted((folder / language).rglob("*.yaml")) if folder else []

    def _custom_signature(self) -> object:
        try:
            return [
                (path, path.stat().st_mtime_ns, path.stat().st_size)
                for language in self._settings.languages
                for path in self._custom_files(language)
            ]
        except OSError:
            return None

    def _custom_sentences(self, language: str) -> list[Mapping[str, Any]]:
        documents: list[Mapping[str, Any]] = []
        for path in self._custom_files(language):
            try:
                document = load(path.read_text(encoding="utf-8"))
                if isinstance(document, dict) and document.get("intents"):
                    # Try it alone, so a wrong file does not spoil the others.
                    LocalGrammar(language, Home(language), [document])
                    documents.append(document)
            except (OSError, ValueError, TypeError, AttributeError, KeyError, yaml.YAMLError) as e:
                _LOGGER.warning(
                    "%s was left out: %s", path, str(e).splitlines()[0] if str(e) else e
                )
        return documents

    # ---------------------------------------------------------------- correcting

    def language_for(self, requested: str | None) -> str | None:
        """Return the pack for a language such as `es-CL`, or None if there is none."""
        if requested:
            code = re.split(r"[-_]", requested)[0].lower()
            return code if code in self._settings.languages else None
        if len(self._settings.languages) == 1:
            return self._settings.languages[0]
        if self._home is not None and self._home.language in self._settings.languages:
            return self._home.language
        return None

    def vocabulary_for_stt(self) -> tuple[list[str], list[str]]:
        """Return the names and the phrases that a speech-to-text should expect.

        The phrases the user wrote always go. What was read from the home, only if it is wanted.
        """
        names: list[str] = []
        phrases = list(self._settings.phrases)
        ready = next(iter(self._ready.values()), None)
        if ready is not None and self._settings.send_names_to_stt:
            names += ready.names[: self._settings.max_stt_names]
            phrases += ready.phrases[:MAX_AUTOMATION_PHRASES]
        unique: dict[str, str] = {}
        for phrase in phrases:
            unique.setdefault(phrase.casefold(), phrase)
        return names, list(unique.values())

    async def correct(
        self, text: str, language: str | None, stt_seconds: float | None = None
    ) -> str:
        """Return the final text. Whatever happens, it returns something and in time.

        `stt_seconds` is what the speech-to-text took after the audio ended, or None if it answered
        before that. It is only written down.
        """
        start = time.perf_counter()
        steps: list[_Step] = []

        def note(step: str) -> None:
            steps.append(_Step(_milliseconds(start), step))

        if self._settings.mode is Mode.OFF:
            decision = unchanged(text, Outcome.NO_CANDIDATE, "MODE is off")
        else:
            try:
                async with asyncio.timeout(self._settings.max_delay_ms / 1000):
                    decision = await self.decide(text, language, note)
            except TimeoutError:
                decision = unchanged(text, Outcome.TIMEOUT, "it was taking too long")
            except Exception:  # the original text is always better than no text
                _LOGGER.exception("The correction failed; the original text is used")
                decision = unchanged(text, Outcome.ERROR, "internal error")
        final = text if self._settings.mode is Mode.OBSERVE else decision.result
        self._write_down(decision, final, language, steps, _milliseconds(start), stt_seconds)
        return final

    async def decide(
        self, text: str, language: str | None, note: Callable[[str], None] = lambda _: None
    ) -> Decision:
        """Correct and confirm, telling each step. The caller sets the time limit."""
        if not text.strip():
            return unchanged(text, Outcome.NO_CANDIDATE, "the speech-to-text heard nothing")
        code = self.language_for(language)
        if code is None:
            return unchanged(text, Outcome.UNSUPPORTED, "there is no pack for this language")
        ready = self._ready.get(code)
        if ready is None:
            return unchanged(text, Outcome.NO_CANDIDATE, "the home is not known yet")
        if len(text.split()) > MAX_WORDS:
            return unchanged(text, Outcome.NO_CANDIDATE, "it is too long to be an order")

        # The local grammar is the same one Home Assistant uses. If it understands the sentence
        # there is nothing to correct, and asking would only add a delay.
        known = ready.grammar.understand(text)
        room_needed = False
        if known is None:
            known = ready.grammar.understand(text, in_a_room=True)
            if known is not None and known.accepts_anything:
                # "put the britness at 30%" would search for music called like that.
                known = None
            room_needed = known is not None
        note(f"grammar{', if the room is known' if room_needed else ''}: {what_it_does(known)}")
        if known is None:
            decision = ready.engine.correct(text, note)
        elif known.source is Source.TRIGGER and "{" in known.template:
            decision = ready.engine.correct_open_parts(text, known.template, note)
        else:
            return unchanged(text, Outcome.UNDERSTOOD, "Home Assistant understands it")
        for part in decision.parts:
            if part.kind not in {"action", "extra"}:  # the action was told before
                note(f"{part.kind}: {part.heard!r} -> {part.matched!r} ({part.score:.0%})")
        if not decision.changed or decision.check is None:
            return decision
        return await self._confirm(ready, decision, code, known, note)

    async def _confirm(
        self,
        ready: _Ready,
        decision: Decision,
        code: str,
        known: Understanding | None,
        note: Callable[[str], None],
    ) -> Decision:
        """Nothing goes out unless Home Assistant understands it as intended."""
        check = decision.check
        assert check is not None  # noqa: S101 - the caller looked at it
        answers = None
        if self.interpreter is not None:
            note("asking Home Assistant about both sentences, without running them")
            answers = await self.interpreter.interpret([decision.original, decision.result], code)
        in_a_room = check.kind is CheckKind.ROOM
        if answers is not None:
            before, after = answers
            note(f"Home Assistant, {decision.original!r}: {what_it_does(before)}")
            note(f"Home Assistant, {decision.result!r}: {what_it_does(after)}")
            if before is not None and before.template != (known.template if known else None):
                return unchanged(
                    decision.original, Outcome.UNDERSTOOD, "Home Assistant understands it"
                )
            by = "Home Assistant"
            if in_a_room and after is None:
                # Home Assistant does not know the room now, but it will when the order arrives.
                after, by = ready.grammar.understand(decision.result, in_a_room=True), "the grammar"
                note(f"grammar, once the room is known: {what_it_does(after)}")
        else:
            by = "the local grammar"
            after = ready.grammar.understand(decision.result, in_a_room=in_a_room)
            note("Home Assistant is not available")
            note(f"grammar, {decision.result!r}: {what_it_does(after)}")
            if not decision.only_candidate or (decision.score or 0) < OFFLINE_SCORE:
                return decision.rejected(
                    Outcome.UNCONFIRMED, "Home Assistant could not be asked to confirm it"
                )
        if after is None or not confirms(check, after):
            return decision.rejected(Outcome.UNCONFIRMED, "the result would not do what was asked")
        if not self._settings.allow_sensitive_actions and opens_something(ready.home, after):
            return decision.rejected(Outcome.SENSITIVE, "it would open or unlock something")
        return replace(decision, confirmed_by=by)

    # ---------------------------------------------------------------- telling what happened

    def _write_down(
        self,
        decision: Decision,
        final: str,
        language: str | None,
        steps: Sequence[_Step],
        took: float,
        stt_seconds: float | None,
    ) -> None:
        """Write one message with everything, so two sentences at once do not get mixed."""
        heard = decision.original
        understood = None  # unknown: the grammar was not even asked
        if steps:
            understood = decision.outcome is Outcome.UNDERSTOOD or final != heard
        details = Details(
            {
                "event": "sentence",
                "outcome": decision.outcome,
                "reason": decision.reason,
                "score": decision.score,
                "confirmed_by": decision.confirmed_by or None,
                "changed": final != heard,
                # If not, a language model answers it, or nobody does.
                "understood_locally": understood,
                "mode": self._settings.mode,
                "language": language,
                "took_ms": round(took, 1),
                "stt_ms": None if stt_seconds is None else round(stt_seconds * 1000),
                "stt_early": stt_seconds is None,
            },
            {
                "heard": heard,
                "proposed": decision.result if decision.changed else None,
                "sent": final,
                "parts": [asdict(part) for part in decision.parts if part.kind != "extra"],
                "steps": [{"at_ms": round(step.at, 1), "what": step.what} for step in steps],
            },
            [
                f"  in:  {heard!r} (language: {language or 'not given'})",
                *(["  the speech-to-text answered before the audio ended"] * (stt_seconds is None)),
                *(f"  {step.at:4.0f} ms  {step.what}" for step in steps),
                f"  out: {final!r}" + (" (unchanged)" if final == heard else ""),
            ],
        )
        level = VERBOSE if self._settings.mode is Mode.OFF else logging.INFO
        summary = describe(decision, self._settings.mode)
        _LOGGER.log(level, "%s, %.0f ms", summary, took, extra=details())
        if self.answers is not None:
            try:
                self.answers.expect(final, details)
            except Exception:  # knowing who answers is never worth a sentence
                _LOGGER.exception("The sentence was not written down for LLM_LOG")


def _milliseconds(start: float) -> float:
    return (time.perf_counter() - start) * 1000


def describe(decision: Decision, mode: Mode = Mode.CORRECT) -> str:
    """Tell what happened without revealing what was said."""
    if not decision.changed:
        return f"No changes: {decision.reason}"
    verb = "It would be corrected" if mode is Mode.OBSERVE else "Corrected"
    score = f" ({decision.score:.0%})" if decision.score is not None else ""
    confirmed = f", confirmed by {decision.confirmed_by}" if decision.confirmed_by else ""
    return f"{verb}: {decision.reason}{score}{confirmed}"

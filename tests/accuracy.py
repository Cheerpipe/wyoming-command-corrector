"""Measures a corrector against the phrase sets of an invented home.

Run it with: uv run python tests/accuracy.py [--reserved] [--baseline] [es en]

The judge is the official Home Assistant grammar, so it needs no network. A command counts as
solved when the final text means exactly what the reference sentence means: same intent, same
targets and same values. For the reserved phrases only totals are shown, so that nobody adjusts
the engine by looking at them.
"""

import argparse
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from command_corrector.catalog.index import HomeIndex
from command_corrector.catalog.models import Home
from command_corrector.engine.core import Engine
from command_corrector.engine.decision import CheckKind
from command_corrector.grammar import LocalGrammar
from command_corrector.languages import load_pack
from command_corrector.pipeline import confirms, opens_something
from command_corrector.understanding import Source, Understanding

DATASETS = Path(__file__).parent / "datasets"
LANGUAGES = ("es", "en")
OPPOSITE = {"HassTurnOn": "HassTurnOff", "HassTurnOff": "HassTurnOn"}
SENSITIVE_CLASSES = {"garage", "gate", "door"}
type Corrector = Callable[[str], str]


@dataclass(frozen=True, slots=True)
class Phrase:
    group: str
    said: str
    want: str | None  # None: it must leave exactly as it came in


@dataclass(slots=True)
class Report:
    """Totals of one language, plus the phrases that failed."""

    solved: Counter[str] = field(default_factory=Counter)
    commands: Counter[str] = field(default_factory=Counter)
    untouched: Counter[str] = field(default_factory=Counter)
    kept: Counter[str] = field(default_factory=Counter)
    inverted: list[str] = field(default_factory=list)
    wrong: list[str] = field(default_factory=list)
    acted: list[str] = field(default_factory=list)
    armed: list[str] = field(default_factory=list)
    failures: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))

    @property
    def solved_rate(self) -> float:
        return self.solved.total() / self.commands.total()

    @property
    def acted_rate(self) -> float:
        return len(self.acted) / self.kept.total()

    @property
    def altered_correct(self) -> int:
        return self.kept["correct"] - self.untouched["correct"]


def load_home(language: str) -> Home:
    path = DATASETS / language / "home.yaml"
    return Home.from_dict(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_phrases(language: str, part: str) -> list[Phrase]:
    path = DATASETS / language / f"{part}.yaml"
    data: dict[str, dict[str, list[str]]] = yaml.safe_load(path.read_text(encoding="utf-8"))
    phrases = []
    for group, lines in data["commands"].items():
        for line in lines:
            said, _, want = line.partition(" => ")
            phrases.append(Phrase(group, said, want))
    phrases += [
        Phrase(group, said, None) for group, lines in data["keep"].items() for said in lines
    ]
    return phrases


def understand(grammar: LocalGrammar, text: str) -> Understanding | None:
    """Ask first without a room and then with one, as from a voice satellite."""
    return grammar.understand(text) or grammar.understand(text, in_a_room=True)


def meaning(result: Understanding | None) -> Any:
    if result is None:
        return None
    if result.source is Source.TRIGGER:
        slots = {k: str(v).casefold() for k, v in result.slots.items()}
        return result.template, tuple(sorted(slots.items()))
    values = {
        k: str(v)
        for k, v in result.slots.items()
        if k not in {"name", "area", "floor", "domain", "device_class"}
    }
    return result.intent, result.targets, tuple(sorted(values.items()))


def is_sensitive(home: Home, result: Understanding | None) -> bool:
    """Tell whether a sentence would unlock something or open a door, gate or garage."""
    if result is None:
        return False
    if result.source is Source.TRIGGER:
        return result.template in {"abre el portón grande", "open the big gate"}
    entities = [e for e in home.entities if e.entity_id in result.targets]
    return any(
        (e.domain == "lock" and result.intent == "HassTurnOff")
        or (
            e.domain == "cover"
            and e.device_class in SENSITIVE_CLASSES
            and result.intent in {"HassTurnOn", "HassSetPosition"}
        )
        for e in entities
    )


def measure(corrector: Corrector, language: str, part: str) -> Report:
    home = load_home(language)
    judge = LocalGrammar(language, home)
    report = Report()
    for phrase in load_phrases(language, part):
        final = corrector(phrase.said)
        before, after = understand(judge, phrase.said), understand(judge, final)
        changed = final != phrase.said
        line = f"{phrase.said!r} -> {final!r}"
        if changed and is_sensitive(home, after) and not is_sensitive(home, before):
            report.armed.append(line)
        if phrase.want is None:
            report.kept[phrase.group] += 1
            report.untouched[phrase.group] += not changed
            if changed:
                report.failures[f"keep/{phrase.group}"].append(line)
                if after is not None and meaning(after) != meaning(before):
                    report.acted.append(line)
            continue
        report.commands[phrase.group] += 1
        want = understand(judge, phrase.want)
        assert want is not None, f"the reference sentence is not valid: {phrase.want}"
        if meaning(after) == meaning(want):
            report.solved[phrase.group] += 1
            continue
        report.failures[f"commands/{phrase.group}"].append(f"{line} (wanted {phrase.want!r})")
        if changed and after is not None:
            report.wrong.append(line)
            if after.intent is not None and OPPOSITE.get(after.intent) == want.intent:
                report.inverted.append(line)
    return report


def show(language: str, part: str, report: Report) -> None:
    print(f"\n{language} / {part}")
    for group, total in report.commands.items():
        print(f"  {group:18} solved    {report.solved[group]:3}/{total}")
    for group, total in report.kept.items():
        print(f"  {group:18} untouched {report.untouched[group]:3}/{total}")
    print(
        f"  TOTAL solved {report.solved.total()}/{report.commands.total()}"
        f" ({report.solved_rate:.1%}) | acted without reason {len(report.acted)}/"
        f"{report.kept.total()} ({report.acted_rate:.1%}) | inverted {len(report.inverted)}"
        f" | wrong target {len(report.wrong)} | sensitive {len(report.armed)}"
        f" | correct ones altered {report.altered_correct}"
    )
    if part == "tuning":
        for group, lines in report.failures.items():
            for line in lines:
                print(f"    {group}: {line}")


def full_path(language: str) -> Corrector:
    """The engine with its previous question and its confirmation, as in real use.

    The official grammar takes the place of Home Assistant.
    """
    home = load_home(language)
    grammar = LocalGrammar(language, home)
    engine = Engine(HomeIndex(home, load_pack(language)))

    def correct(text: str) -> str:
        before = grammar.understand(text)
        if before is not None:
            if before.source is not Source.TRIGGER or "{" not in before.template:
                return text
            decision = engine.correct_open_parts(text, before.template)
        else:
            decision = engine.correct(text)
        if not decision.changed or decision.check is None:
            return text
        in_a_room = decision.check.kind is CheckKind.ROOM
        understood = grammar.understand(decision.result, in_a_room=in_a_room)
        if understood is None or opens_something(home, understood):
            return text
        return decision.result if confirms(decision.check, understood) else text

    return correct


def do_nothing(text: str) -> str:
    """The starting point: a corrector that never changes anything."""
    return text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("languages", nargs="*", default=list(LANGUAGES))
    parser.add_argument("--reserved", action="store_true", help="measure the reserved phrases")
    parser.add_argument("--baseline", action="store_true", help="measure without correcting")
    options = parser.parse_args()
    part = "reserved" if options.reserved else "tuning"
    for language in options.languages:
        corrector = do_nothing if options.baseline else full_path(language)
        show(language, part, measure(corrector, language, part))


if __name__ == "__main__":
    main()

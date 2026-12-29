import logging
import re
from pathlib import Path

import pytest

from command_corrector.catalog.index import HomeIndex
from command_corrector.catalog.models import Entity, Home
from command_corrector.engine.core import Engine
from command_corrector.languages import AVAILABLE, load_pack
from command_corrector.user_config.files import UserFiles, template
from command_corrector.user_config.loader import (
    SECTIONS,
    UnreadableFileError,
    load_user_config,
)
from command_corrector.user_config.models import UserConfig, UserSentence


def read(text: str, language: str = "en") -> tuple[UserConfig, list[str]]:
    config, problems = load_user_config(text, load_pack(language))
    return config, [str(problem) for problem in problems]


@pytest.mark.parametrize("text", ["", "\n\n", "# nothing\n", "aliases:\n", "sentences: []\n"])
def test_an_empty_file_is_normal(text: str) -> None:
    assert read(text) == (UserConfig(), [])


@pytest.mark.parametrize("language", AVAILABLE)
def test_the_template_is_empty_until_something_is_turned_on(language: str) -> None:
    assert read(template(language), language) == (UserConfig(), [])


@pytest.mark.parametrize("language", AVAILABLE)
def test_every_example_of_the_template_works(language: str) -> None:
    """Turning on an example is deleting `# ` at the start of its lines, as the file explains."""
    text = re.sub(r"^# ", "", template(language), flags=re.MULTILINE)
    config, problems = read(text, language)
    assert problems == []
    for section in SECTIONS:
        value = config.actions if section == "synonyms" else getattr(config, section, None)
        assert value, section
    assert config.types
    index = HomeIndex(Home(language, triggers=()), load_pack(language), config)
    said = {sentence.output for sentence in index.sentences.entries}
    assert said & {"hora de leer", "reading time"}
    assert said & {"activa modo cine", "activate movie night"}


def test_a_bad_entry_does_not_spoil_the_rest() -> None:
    config, problems = read(
        """\
replacements:
  lamb: lamp
  broken: [a, b]
sentences:
  - "(story time"
  - "<nothing> time"
  - bath time
  - out: only
thresholds:
  name: 7
  area: 0.9
nonsense: 1
"""
    )
    assert config.replacements == {"lamb": "lamp"}
    assert config.sentences == (UserSentence("bath time"),)
    assert config.thresholds.area == 0.9
    assert config.thresholds.name == 0.8
    assert [problem.split(":")[0] for problem in problems] == [
        "line 3",
        "line 5",
        "line 6",
        "line 8",
        "line 10",
        "line 12",
    ]


def test_repeated_keys_are_reported() -> None:
    config, problems = read("aliases:\n  lamp: [sun]\n  lamp: [moon]\naliases:\n  fan: [wind]\n")
    assert config.aliases == {"lamp": ("moon",), "fan": ("wind",)}
    assert [problem.split(":")[0] for problem in problems] == ["line 3", "line 4"]


def test_plain_no_on_and_off_are_words() -> None:
    config, problems = read("never_correct: [no, on]\nreplacements:\n  offf: off\n")
    assert config.never_correct == ("no", "on")
    assert config.replacements == {"offf": "off"}
    assert not problems


def test_a_synonym_for_opposite_actions_is_ignored() -> None:
    config, problems = read(
        "synonyms:\n  turn on: [zap, shut off]\n  turn off: [zap, kill]\n  dance: [boogie]\n"
    )
    assert config.actions == {"turn_off": ("kill",)}
    assert len(problems) == 4


def test_a_file_that_is_not_yaml_says_where() -> None:
    with pytest.raises(UnreadableFileError, match="line 2"):
        read('aliases:\n  "lamp: [sun]\n')
    with pytest.raises(UnreadableFileError):
        read("- just\n- a list\n")


def test_files_of_the_old_proxy() -> None:
    config, problems = read(
        """\
sentences:
  - <turn_on> [the] <light>
  - <turn_on> everything
  - in: play {track}
    out: music {track}
  - volume to {level}%
lists:
  track:
    values: [jazz, rock]
  level:
    values:
      - {in: ten, out: 10}
      - in: "(max|maximum)"
        out: 100
expansion_rules:
  turn_on: (turn on|switch on)
  light: "{light}"
no_correct_patterns:
  - ^play .*
  - "("
"""
    )
    assert {sentence.text for sentence in config.sentences} == {
        "turn on everything",
        "switch on everything",
        "play jazz",
        "play rock",
        "volume to ten%",
        "volume to max%",
        "volume to maximum%",
    }
    assert UserSentence("play jazz", "music jazz") in config.sentences
    assert UserSentence("volume to max%", "volume to 100%") in config.sentences
    assert config.never_patterns == ("^play .*",)
    assert "1 left out" in problems[0]
    assert "not valid" in problems[1]


def test_too_many_variants_are_cut() -> None:
    config, problems = read('sentences: ["' + "(a|b|c|d|e) " * 9 + '"]')
    assert len(config.sentences) == 400
    assert "too many" in problems[0]


def test_rules_that_never_end() -> None:
    _, problems = read("sentences: [<a>]\nexpansion_rules: {a: <b>, b: <a>}\n")
    assert "without end" in problems[0]


def test_missing_files_are_created_but_never_replaced(tmp_path: Path) -> None:
    (tmp_path / "es.yaml").write_text("aliases: {Lámpara: [sol]}\n")
    files = UserFiles(tmp_path, AVAILABLE)
    files.create_missing()
    assert (tmp_path / "en.yaml").read_text() == template("en")
    assert files.refresh() == {"es"}
    assert files.configs["es"].aliases == {"Lámpara": ("sol",)}


def test_a_read_only_folder_is_fine(tmp_path: Path) -> None:
    tmp_path.chmod(0o500)
    try:
        files = UserFiles(tmp_path, ("es",))
        files.create_missing()
        assert files.refresh() == set()
    finally:
        tmp_path.chmod(0o700)


def test_changes_are_noticed_even_if_the_editor_replaces_the_file(tmp_path: Path) -> None:
    path = tmp_path / "en.yaml"
    path.write_text("never_correct: [play]\n")
    files = UserFiles(tmp_path, ("en",))
    assert files.refresh() == {"en"}
    assert files.refresh() == set()
    other = tmp_path / "en.yaml.tmp"
    other.write_text("never_correct: [stop]\n")
    other.replace(path)
    assert files.refresh() == {"en"}
    assert files.configs["en"].never_correct == ("stop",)
    path.unlink()
    assert files.refresh() == {"en"}
    assert files.configs["en"] == UserConfig()


def test_a_broken_file_keeps_the_previous_version(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "en.yaml"
    path.write_text("never_correct: [play]\n")
    files = UserFiles(tmp_path, ("en",))
    files.refresh()
    path.write_text('never_correct: ["play\n')
    with caplog.at_level(logging.WARNING):
        assert files.refresh() == set()
        assert files.refresh() == set()
    assert files.configs["en"].never_correct == ("play",)
    assert len(caplog.records) == 1
    assert "previous version stays in use" in caplog.text


def test_an_alias_for_something_unknown_is_a_warning() -> None:
    config, _ = read("aliases: {Lamp: [sun], Ghost: [boo]}\n")
    home = Home("en", (Entity("light.a", ("Lamp",)),))
    index = HomeIndex(home, load_pack("en"), config)
    assert index.warnings == ["aliases: 'Ghost' is not a name Assist knows"]
    assert Engine(index, config).correct("turn on the sunn").result == "turn on Lamp"


def test_sentences_that_are_already_automations_are_reported() -> None:
    config, _ = read("sentences: [bath time, story time]\n")
    index = HomeIndex(Home("en", triggers=("bath time",)), load_pack("en"), config)
    assert "1 can be deleted" in index.warnings[0]

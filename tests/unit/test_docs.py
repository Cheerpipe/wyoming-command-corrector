"""The guides have to tell the truth: links, options and examples are checked."""

import re
import unicodedata
from dataclasses import fields
from pathlib import Path

import pytest
import yaml

from command_corrector.settings import Settings, load_settings
from support import engine_for

ROOT = Path(__file__).resolve().parents[2]
PAIRS = {
    "README.md": "README.es.md",
    "docs/en/installation.md": "docs/es/instalacion.md",
    "docs/en/configuration.md": "docs/es/configuracion.md",
    "docs/en/how-it-works.md": "docs/es/como-funciona.md",
    "docs/en/troubleshooting.md": "docs/es/problemas.md",
    "docs/en/migration.md": "docs/es/migracion.md",
    "docs/en/contributing.md": "docs/es/contribuir.md",
}
GUIDES = [*PAIRS, *PAIRS.values()]


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def anchors(text: str) -> set[str]:
    """The name GitHub gives to each heading."""
    titles = re.findall(r"^#+ (.+)$", text, re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", title.lower()).strip().replace(" ", "-") for title in titles}


def test_every_guide_is_in_both_languages() -> None:
    written = {str(path.relative_to(ROOT)) for path in (ROOT / "docs").glob("e[ns]/*.md")}
    assert written | {"README.md", "README.es.md"} == set(GUIDES)


@pytest.mark.parametrize("name", [*GUIDES, "docs/diseno.md", "docs/plan.md"])
def test_links(name: str) -> None:
    for link in re.findall(r"\]\(([^)]+)\)", read(name)):
        if link.startswith("http"):
            continue
        path, _, anchor = link.partition("#")
        target = (ROOT / name).parent / path if path else ROOT / name
        assert target.exists(), link
        if anchor:
            found = anchors(target.read_text(encoding="utf-8"))
            assert unicodedata.normalize("NFC", anchor) in found, (link, found)


@pytest.mark.parametrize(("name", "language"), [("README.md", "en"), ("README.es.md", "es")])
def test_the_examples_of_the_readme(name: str, language: str) -> None:
    table = read(name).split("\n\n")
    rows = next(part for part in table if part.startswith("| ") and "Home Assistant" in part)
    examples = [
        [cell.strip() for cell in row.strip("|").split("|")] for row in rows.splitlines()[2:]
    ]
    assert len(examples) == 5
    for heard, expected in examples:
        assert engine_for(language).correct(heard).result == expected


@pytest.mark.parametrize("name", ["docs/en/configuration.md", "docs/es/configuracion.md"])
def test_options(name: str) -> None:
    rows = re.findall(r"^\| `([A-Z_]+)` \| (?:`([^`]*)`)? ?\|", read(name), re.MULTILINE)
    documented = dict(rows)
    example = dict(re.findall(r"^#?([A-Z_]+)=(.*)$", read(".env.example"), re.MULTILINE))
    assert documented.keys() == example.keys()
    for option, value in documented.items():
        if option != "CUSTOM_SENTENCES":
            assert example[option] == value, option

    # What the guide calls the starting value is what the program does without the option.
    needed = {"STT_URI": "stt:1", "HASS_URI": "hass", "HASS_TOKEN": "x"}
    options = {key: value for key, value in documented.items() if value}
    assert load_settings(needed | options) == load_settings(needed)
    named = {field.name.upper() for field in fields(Settings)}
    assert all(f"`{option}`" in read(name) for option in named)


@pytest.mark.parametrize("name", GUIDES)
def test_yaml_blocks_are_valid(name: str) -> None:
    for block in re.findall(r"```yaml\n(.*?)```", read(name), re.DOTALL):
        assert isinstance(yaml.safe_load(block), dict)


def test_both_compose_files_agree() -> None:
    ours, example = (
        yaml.safe_load(read(name))["services"]["command-corrector"]
        for name in ("compose.yaml", "examples/compose.yaml")
    )
    assert ours.keys() - example.keys() == {"build", "env_file"}
    assert ours["secrets"] == example["secrets"]
    assert ours["security_opt"] == example["security_opt"]

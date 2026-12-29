"""The package installs and knows its version."""

import command_corrector


def test_version() -> None:
    assert command_corrector.__version__ != "0.0.0"

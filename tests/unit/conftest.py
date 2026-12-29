"""Fixtures shared by the unit tests."""

import pytest

from command_corrector.engine.core import Engine
from support import engine_for


@pytest.fixture
def es() -> Engine:
    return engine_for("es")


@pytest.fixture
def en() -> Engine:
    return engine_for("en")

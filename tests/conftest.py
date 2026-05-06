"""pytest global fixtures."""
import sys
import tempfile
from pathlib import Path

import pytest

# Ensure app/ is importable
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def temp_dir():
    """Create a temporary directory, cleaned up after test."""
    with tempfile.TemporaryDirectory() as d:
        yield Path(d)


@pytest.fixture(autouse=True)
def disable_db(monkeypatch):
    """Prevent tests from modifying the real database.

    Individual test modules can override this fixture to use a test database.
    """
    monkeypatch.setenv("DOC_TRANSLATOR_TEST", "1")

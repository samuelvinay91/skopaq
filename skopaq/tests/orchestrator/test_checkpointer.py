import pytest
from unittest.mock import patch
from src.orchestrator.checkpointer import get_checkpointer, reset_checkpointer


def test_get_checkpointer_fallback():
    """Without DATABASE_URL, returns MemorySaver."""
    reset_checkpointer()
    with patch("src.orchestrator.checkpointer.get_settings") as mock_settings:
        mock_settings.return_value.database_url = ""
        cp = get_checkpointer()
        from langgraph.checkpoint.memory import MemorySaver
        assert isinstance(cp, MemorySaver)


def test_get_checkpointer_is_cached():
    """Calling get_checkpointer twice returns the same instance."""
    reset_checkpointer()
    with patch("src.orchestrator.checkpointer.get_settings") as mock_settings:
        mock_settings.return_value.database_url = ""
        cp1 = get_checkpointer()
        cp2 = get_checkpointer()
        assert cp1 is cp2


def test_reset_checkpointer():
    """Reset clears the cached instance."""
    reset_checkpointer()
    with patch("src.orchestrator.checkpointer.get_settings") as mock_settings:
        mock_settings.return_value.database_url = ""
        cp1 = get_checkpointer()
        reset_checkpointer()
        cp2 = get_checkpointer()
        assert cp1 is not cp2

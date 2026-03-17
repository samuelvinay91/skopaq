"""Tests for Langfuse tracing integration."""
import pytest
from unittest.mock import patch, MagicMock

from src.core.tracing import setup_tracing


def test_setup_tracing_enabled():
    """When Langfuse keys are set, success_callback is configured."""
    with patch("src.core.tracing.get_settings") as mock_settings:
        mock_settings.return_value.langfuse_public_key = "pk-lf-test"
        mock_settings.return_value.langfuse_secret_key = "sk-lf-test"
        mock_settings.return_value.langfuse_host = "http://langfuse:3000"

        with patch("src.core.tracing.litellm") as mock_litellm:
            setup_tracing()
            assert "langfuse" in mock_litellm.success_callback
            assert "langfuse" in mock_litellm.failure_callback


def test_setup_tracing_disabled():
    """When Langfuse keys are not set, callbacks are not modified."""
    with patch("src.core.tracing.get_settings") as mock_settings:
        mock_settings.return_value.langfuse_public_key = None
        mock_settings.return_value.langfuse_secret_key = None
        mock_settings.return_value.langfuse_host = "http://langfuse:3000"

        with patch("src.core.tracing.litellm") as mock_litellm:
            mock_litellm.success_callback = []
            mock_litellm.failure_callback = []
            setup_tracing()
            assert mock_litellm.success_callback == []

"""Tests for startup validation."""
import pytest
from unittest.mock import patch, MagicMock

from src.core.startup import validate_models


def test_validate_models_warns_no_vision():
    """Warns when premium model doesn't support vision."""
    with patch("src.core.startup.get_settings") as mock_settings:
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-haiku-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"

        with patch("src.core.startup.litellm") as mock_litellm:
            mock_litellm.supports_vision.return_value = False
            warnings = validate_models()
            assert any("vision" in w.lower() for w in warnings)


def test_validate_models_no_warnings_with_vision():
    """No warnings when premium model supports vision."""
    with patch("src.core.startup.get_settings") as mock_settings:
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-haiku-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"

        with patch("src.core.startup.litellm") as mock_litellm:
            mock_litellm.supports_vision.return_value = True
            warnings = validate_models()
            assert not any("vision" in w.lower() for w in warnings)

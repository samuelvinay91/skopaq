import os
from unittest.mock import patch

from src.core.config import Settings, get_settings


def test_settings_defaults():
    s = Settings(anthropic_api_key="sk-ant-test")
    assert s.model == "claude-sonnet-4-5"
    assert s.max_tokens == 4096
    assert s.database_url.startswith("postgresql://")


def test_settings_custom(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.setenv("SKOPAQ_MODEL", "claude-haiku-4-5")
    s = Settings()
    assert s.anthropic_api_key == "sk-ant-test-key"
    assert s.model == "claude-haiku-4-5"


def test_settings_multi_model_defaults():
    """fast_model and premium_model default to model when not set."""
    with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=True):
        get_settings.cache_clear()
        s = Settings()
        assert s.fast_model == s.model
        assert s.premium_model == s.model


def test_settings_multi_model_explicit():
    """Explicit fast/premium models override defaults."""
    with patch.dict(os.environ, {
        "ANTHROPIC_API_KEY": "sk-ant-test",
        "SKOPAQ_FAST_MODEL": "claude-haiku-4-5",
        "SKOPAQ_PREMIUM_MODEL": "claude-opus-4-5",
    }, clear=True):
        get_settings.cache_clear()
        s = Settings()
        assert s.fast_model == "claude-haiku-4-5"
        assert s.premium_model == "claude-opus-4-5"


def test_settings_budget_limit():
    """Budget limit defaults to 5.0 USD."""
    s = Settings()
    assert s.budget_limit == 5.0


def test_settings_mcp_api_key_optional():
    """MCP API key is None by default."""
    s = Settings()
    assert s.mcp_api_key is None


def test_settings_cognee_url():
    """Cognee URL defaults to http://cognee:8000."""
    s = Settings()
    assert s.cognee_url == "http://cognee:8000"


def test_settings_langfuse_optional():
    """Langfuse keys are None by default (tracing disabled)."""
    s = Settings()
    assert s.langfuse_public_key is None
    assert s.langfuse_secret_key is None

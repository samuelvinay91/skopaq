from src.core.config import Settings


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

"""Skopaq configuration — Anthropic-only, minimal settings."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """All configuration via environment variables."""

    # AI
    anthropic_api_key: str = Field("sk-ant-placeholder", alias="ANTHROPIC_API_KEY")
    model: str = Field("claude-sonnet-4-5", alias="SKOPAQ_MODEL")
    max_tokens: int = Field(4096, alias="SKOPAQ_MAX_TOKENS")

    # Database
    database_url: str = Field(
        "postgresql://skopaq:skopaq@localhost:5432/skopaq",
        alias="DATABASE_URL",
    )

    # Redis
    redis_url: str = Field("redis://localhost:6379/0", alias="REDIS_URL")

    # Browser
    headless: bool = Field(True, alias="SKOPAQ_HEADLESS")
    browser_timeout_ms: int = Field(30000, alias="SKOPAQ_BROWSER_TIMEOUT")

    # Pipeline
    max_heal_attempts: int = Field(3, alias="SKOPAQ_MAX_HEAL_ATTEMPTS")
    max_pages_to_crawl: int = Field(20, alias="SKOPAQ_MAX_PAGES")

    model_config = {"env_prefix": "", "case_sensitive": False, "populate_by_name": True}


@lru_cache
def get_settings() -> Settings:
    return Settings()

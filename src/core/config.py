"""Skopaq configuration — multi-model, production settings."""
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """All configuration via environment variables."""

    # AI — multi-model tiers
    anthropic_api_key: str = Field("", alias="ANTHROPIC_API_KEY")
    model: str = Field("claude-sonnet-4-5", alias="SKOPAQ_MODEL")
    fast_model: str = Field("", alias="SKOPAQ_FAST_MODEL")
    premium_model: str = Field("", alias="SKOPAQ_PREMIUM_MODEL")
    api_base: str = Field("", alias="SKOPAQ_API_BASE")
    max_tokens: int = Field(4096, alias="SKOPAQ_MAX_TOKENS")
    budget_limit: float = Field(5.0, alias="SKOPAQ_BUDGET_LIMIT")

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

    # MCP auth (optional)
    mcp_api_key: str | None = Field(None, alias="SKOPAQ_MCP_API_KEY")

    # Cognee
    cognee_url: str = Field("http://cognee:8000", alias="SKOPAQ_COGNEE_URL")
    cognee_enabled: bool = Field(True, alias="SKOPAQ_COGNEE_ENABLED")

    # Langfuse (optional — disabled if keys not set)
    langfuse_public_key: str | None = Field(None, alias="LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key: str | None = Field(None, alias="LANGFUSE_SECRET_KEY")
    langfuse_host: str = Field("http://langfuse:3000", alias="LANGFUSE_HOST")

    model_config = {"env_prefix": "", "case_sensitive": False, "populate_by_name": True}

    @model_validator(mode="after")
    def _default_tiers(self):
        """Default fast/premium to model if not explicitly set."""
        if not self.fast_model:
            self.fast_model = self.model
        if not self.premium_model:
            self.premium_model = self.model
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()

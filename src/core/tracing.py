"""Langfuse tracing integration via LiteLLM callbacks."""
import os

import litellm
import structlog

from src.core.config import get_settings

logger = structlog.get_logger()


def setup_tracing() -> None:
    """Configure Langfuse tracing if keys are set."""
    settings = get_settings()

    if not settings.langfuse_public_key or not settings.langfuse_secret_key:
        logger.info("tracing_disabled", reason="Langfuse keys not configured")
        return

    # Set env vars for LiteLLM's Langfuse integration
    os.environ["LANGFUSE_PUBLIC_KEY"] = settings.langfuse_public_key
    os.environ["LANGFUSE_SECRET_KEY"] = settings.langfuse_secret_key
    os.environ["LANGFUSE_HOST"] = settings.langfuse_host

    # Enable LiteLLM callbacks
    litellm.success_callback = ["langfuse"]
    litellm.failure_callback = ["langfuse"]

    logger.info(
        "tracing_enabled",
        host=settings.langfuse_host,
    )

"""Startup validation — fail fast with clear error messages."""
import litellm
import structlog

from src.core.config import get_settings

logger = structlog.get_logger()


def validate_models() -> list[str]:
    """Check model capabilities and return warnings."""
    settings = get_settings()
    warnings = []

    # Check vision support on premium model
    try:
        if not litellm.supports_vision(settings.premium_model):
            msg = (
                f"Premium model '{settings.premium_model}' does not support vision. "
                "Discovery will use text-only analysis (reduced accuracy)."
            )
            warnings.append(msg)
            logger.warning("model_no_vision", model=settings.premium_model)
    except Exception:
        msg = f"Could not verify vision support for '{settings.premium_model}'."
        warnings.append(msg)
        logger.warning("model_check_failed", model=settings.premium_model)

    # Log model configuration
    logger.info(
        "models_configured",
        standard=settings.model,
        fast=settings.fast_model,
        premium=settings.premium_model,
        budget_limit=settings.budget_limit,
    )

    return warnings


async def startup() -> None:
    """Run all startup checks."""
    logger.info("startup_begin")

    # 1. Validate models
    warnings = validate_models()
    for w in warnings:
        logger.warning("startup_warning", message=w)

    # 2. Setup tracing
    from src.core.tracing import setup_tracing
    setup_tracing()

    # 3. Setup checkpointer
    from src.orchestrator.checkpointer import setup_checkpointer
    try:
        await setup_checkpointer()
    except Exception as e:
        logger.warning("checkpointer_setup_failed", error=str(e))

    logger.info("startup_complete")

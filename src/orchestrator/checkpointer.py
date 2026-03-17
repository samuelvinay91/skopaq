"""LangGraph checkpointer — PostgresSaver with MemorySaver fallback."""
from __future__ import annotations

import structlog

from langgraph.checkpoint.memory import MemorySaver

from src.core.config import get_settings

logger = structlog.get_logger()

_checkpointer = None


def get_checkpointer():
    """Get or create the checkpointer instance.

    Uses AsyncPostgresSaver when DATABASE_URL is set, otherwise MemorySaver.
    """
    global _checkpointer
    if _checkpointer is not None:
        return _checkpointer

    settings = get_settings()

    if settings.database_url:
        try:
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

            _checkpointer = AsyncPostgresSaver.from_conn_string(settings.database_url)
            logger.info("checkpointer_init", backend="postgres")
        except Exception as e:
            logger.warning("checkpointer_postgres_failed", error=str(e))
            _checkpointer = MemorySaver()
            logger.info("checkpointer_init", backend="memory_fallback")
    else:
        _checkpointer = MemorySaver()
        logger.info("checkpointer_init", backend="memory")

    return _checkpointer


async def setup_checkpointer() -> None:
    """Initialize the checkpointer (create tables if PostgresSaver)."""
    cp = get_checkpointer()
    if hasattr(cp, "setup"):
        await cp.setup()
        logger.info("checkpointer_setup_complete")


async def shutdown_checkpointer() -> None:
    """Clean shutdown of checkpointer connection."""
    global _checkpointer
    if _checkpointer is not None and hasattr(_checkpointer, "conn"):
        try:
            await _checkpointer.conn.close()
        except Exception:
            pass
    _checkpointer = None


def reset_checkpointer() -> None:
    """Reset cached instance (for testing)."""
    global _checkpointer
    _checkpointer = None

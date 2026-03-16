"""AsyncPG PostgreSQL adapter for Skopaq pipeline data."""
from __future__ import annotations

import json
from typing import Any

import asyncpg
import structlog

from src.storage.models import HealingRecord, PipelineRun

logger = structlog.get_logger()

# ---------------------------------------------------------------------------
# Schema DDL
# ---------------------------------------------------------------------------

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id          TEXT PRIMARY KEY,
    app_url     TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'pending',
    discovery   JSONB,
    test_specs  JSONB NOT NULL DEFAULT '[]'::jsonb,
    results     JSONB NOT NULL DEFAULT '[]'::jsonb,
    healing     JSONB NOT NULL DEFAULT '[]'::jsonb,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS healing_patterns (
    id            SERIAL PRIMARY KEY,
    failure_type  TEXT NOT NULL,
    error_message TEXT NOT NULL DEFAULT '',
    fix_applied   TEXT NOT NULL DEFAULT '',
    success       BOOLEAN NOT NULL DEFAULT FALSE,
    occurrences   INTEGER NOT NULL DEFAULT 1,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_healing_patterns_type
    ON healing_patterns (failure_type);
"""


# ---------------------------------------------------------------------------
# Database adapter
# ---------------------------------------------------------------------------


class Database:
    """Async PostgreSQL adapter backed by an ``asyncpg`` connection pool."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self.pool: asyncpg.Pool | None = None

    # -- lifecycle -----------------------------------------------------------

    async def connect(self) -> None:
        """Create the connection pool."""
        self.pool = await asyncpg.create_pool(dsn=self.dsn, min_size=1, max_size=10)
        logger.info("database_connected", dsn=self.dsn[:30] + "...")

    async def disconnect(self) -> None:
        """Close the connection pool."""
        if self.pool:
            await self.pool.close()
            self.pool = None
            logger.info("database_disconnected")

    async def init_schema(self) -> None:
        """Create tables if they do not exist."""
        await self.execute(_SCHEMA_SQL)
        logger.info("database_schema_initialized")

    # -- low-level helpers ---------------------------------------------------

    def _ensure_pool(self) -> asyncpg.Pool:
        if self.pool is None:
            raise RuntimeError("Database not connected — call connect() first")
        return self.pool

    async def execute(self, query: str, *args: Any) -> str:
        """Execute a query and return the status string."""
        pool = self._ensure_pool()
        return await pool.execute(query, *args)

    async def fetch(self, query: str, *args: Any) -> list[asyncpg.Record]:
        """Execute a query and return all rows."""
        pool = self._ensure_pool()
        return await pool.fetch(query, *args)

    async def fetchrow(self, query: str, *args: Any) -> asyncpg.Record | None:
        """Execute a query and return the first row (or None)."""
        pool = self._ensure_pool()
        return await pool.fetchrow(query, *args)

    async def fetchval(self, query: str, *args: Any) -> Any:
        """Execute a query and return the first column of the first row."""
        pool = self._ensure_pool()
        return await pool.fetchval(query, *args)

    # -- pipeline runs -------------------------------------------------------

    async def save_run(self, run: PipelineRun) -> None:
        """Upsert a PipelineRun (INSERT … ON CONFLICT UPDATE)."""
        await self.execute(
            """
            INSERT INTO pipeline_runs (id, app_url, status, discovery, test_specs,
                                       results, healing, started_at, completed_at)
            VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb, $7::jsonb, $8, $9)
            ON CONFLICT (id) DO UPDATE SET
                app_url      = EXCLUDED.app_url,
                status       = EXCLUDED.status,
                discovery    = EXCLUDED.discovery,
                test_specs   = EXCLUDED.test_specs,
                results      = EXCLUDED.results,
                healing      = EXCLUDED.healing,
                completed_at = EXCLUDED.completed_at
            """,
            run.id,
            run.app_url,
            run.status,
            json.dumps(run.discovery.to_dict()) if run.discovery else None,
            json.dumps([s.to_dict() for s in run.test_specs]),
            json.dumps([r.to_dict() for r in run.results]),
            json.dumps([h.to_dict() for h in run.healing_records]),
            run.started_at,
            run.completed_at,
        )
        logger.debug("pipeline_run_saved", run_id=run.id, status=run.status)

    # -- healing patterns ----------------------------------------------------

    async def save_healing_pattern(self, pattern: HealingRecord) -> None:
        """Insert a healing pattern or bump occurrences on duplicate."""
        await self.execute(
            """
            INSERT INTO healing_patterns (failure_type, error_message, fix_applied,
                                          success, occurrences)
            VALUES ($1, $2, $3, $4, 1)
            ON CONFLICT (id) DO UPDATE SET
                occurrences = healing_patterns.occurrences + 1,
                success     = EXCLUDED.success,
                updated_at  = now()
            """,
            pattern.failure_type,
            pattern.error_message,
            pattern.fix_applied,
            pattern.success,
        )
        logger.debug("healing_pattern_saved", failure_type=pattern.failure_type)

    async def find_healing_patterns(
        self,
        failure_type: str,
        error_message: str | None = None,
        limit: int = 5,
    ) -> list[asyncpg.Record]:
        """Find healing patterns matching failure_type (and optionally error_message)."""
        if error_message:
            return await self.fetch(
                """
                SELECT * FROM healing_patterns
                WHERE failure_type = $1 AND error_message ILIKE '%' || $2 || '%'
                ORDER BY occurrences DESC, updated_at DESC
                LIMIT $3
                """,
                failure_type,
                error_message,
                limit,
            )
        return await self.fetch(
            """
            SELECT * FROM healing_patterns
            WHERE failure_type = $1
            ORDER BY occurrences DESC, updated_at DESC
            LIMIT $2
            """,
            failure_type,
            limit,
        )

"""Tests for the Database adapter — mocked, no real PostgreSQL needed."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.storage.database import Database


class TestDatabaseInit:
    def test_pool_starts_none(self):
        db = Database(dsn="postgresql://localhost/test")
        assert db.pool is None

    def test_dsn_stored(self):
        dsn = "postgresql://user:pass@host:5432/mydb"
        db = Database(dsn=dsn)
        assert db.dsn == dsn


class TestDatabaseConnect:
    @pytest.mark.asyncio
    async def test_connect_creates_pool(self):
        mock_pool = AsyncMock()
        with patch("src.storage.database.asyncpg.create_pool", new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_pool

            db = Database(dsn="postgresql://localhost/test")
            await db.connect()

            mock_create.assert_awaited_once_with(
                dsn="postgresql://localhost/test",
                min_size=1,
                max_size=10,
            )
            assert db.pool is mock_pool

    @pytest.mark.asyncio
    async def test_disconnect_closes_pool(self):
        mock_pool = AsyncMock()
        db = Database(dsn="postgresql://localhost/test")
        db.pool = mock_pool

        await db.disconnect()

        mock_pool.close.assert_awaited_once()
        assert db.pool is None

    @pytest.mark.asyncio
    async def test_disconnect_noop_when_no_pool(self):
        db = Database(dsn="postgresql://localhost/test")
        # Should not raise
        await db.disconnect()
        assert db.pool is None


class TestDatabaseEnsurePool:
    @pytest.mark.asyncio
    async def test_execute_raises_when_not_connected(self):
        db = Database(dsn="postgresql://localhost/test")
        with pytest.raises(RuntimeError, match="not connected"):
            await db.execute("SELECT 1")

    @pytest.mark.asyncio
    async def test_fetch_raises_when_not_connected(self):
        db = Database(dsn="postgresql://localhost/test")
        with pytest.raises(RuntimeError, match="not connected"):
            await db.fetch("SELECT 1")


class TestDatabaseQueries:
    @pytest.mark.asyncio
    async def test_execute_delegates_to_pool(self):
        mock_pool = AsyncMock()
        mock_pool.execute.return_value = "INSERT 0 1"

        db = Database(dsn="postgresql://localhost/test")
        db.pool = mock_pool

        result = await db.execute("INSERT INTO t VALUES ($1)", "a")
        mock_pool.execute.assert_awaited_once_with("INSERT INTO t VALUES ($1)", "a")
        assert result == "INSERT 0 1"

    @pytest.mark.asyncio
    async def test_fetchrow_delegates_to_pool(self):
        mock_pool = AsyncMock()
        mock_pool.fetchrow.return_value = {"id": 1, "name": "test"}

        db = Database(dsn="postgresql://localhost/test")
        db.pool = mock_pool

        row = await db.fetchrow("SELECT * FROM t WHERE id = $1", 1)
        mock_pool.fetchrow.assert_awaited_once()
        assert row["id"] == 1

    @pytest.mark.asyncio
    async def test_fetchval_delegates_to_pool(self):
        mock_pool = AsyncMock()
        mock_pool.fetchval.return_value = 42

        db = Database(dsn="postgresql://localhost/test")
        db.pool = mock_pool

        val = await db.fetchval("SELECT count(*) FROM t")
        assert val == 42

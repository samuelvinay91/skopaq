# tests/healing/test_cognee_client.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.healing.cognee_client import CogneeHealingClient


@pytest.fixture
def client():
    return CogneeHealingClient(base_url="http://cognee:8000")


class TestCogneeHealingClient:
    async def test_store_pattern(self, client):
        with patch.object(client, "_post", new_callable=AsyncMock, return_value={"id": "pat-1"}):
            result = await client.store_pattern(
                error_type="selector_changed",
                error_message="Button #submit not found",
                fix_applied={"fix_type": "update_selector", "new": "#submit-btn"},
            )
            assert result == "pat-1"

    async def test_find_similar(self, client):
        fake_results = [
            {"id": "pat-1", "similarity": 0.92, "error_message": "Button not found", "fix_applied": {"fix_type": "update_selector"}},
        ]
        with patch.object(client, "_post", new_callable=AsyncMock, return_value=fake_results):
            results = await client.find_similar("Submit button missing")
            assert len(results) == 1
            assert results[0]["similarity"] > 0.7

    async def test_find_similar_filters_low_similarity(self, client):
        fake_results = [
            {"id": "pat-1", "similarity": 0.92, "error_message": "Button not found", "fix_applied": {}},
            {"id": "pat-2", "similarity": 0.3, "error_message": "Timeout error", "fix_applied": {}},
        ]
        with patch.object(client, "_post", new_callable=AsyncMock, return_value=fake_results):
            results = await client.find_similar("Submit button missing")
            assert len(results) == 1  # Only the high-similarity one

    async def test_record_outcome(self, client):
        with patch.object(client, "_post", new_callable=AsyncMock, return_value={"ok": True}):
            await client.record_outcome("pat-1", success=True)
            client._post.assert_awaited_once()

    async def test_find_similar_returns_empty_on_error(self, client):
        with patch.object(client, "_post", new_callable=AsyncMock, side_effect=Exception("Connection refused")):
            results = await client.find_similar("anything")
            assert results == []

"""Tests for ReporterAgent."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from src.agents.reporter import ReporterAgent


@patch("src.core.config.get_settings")
def test_reporter_default_tier_is_fast(mock_settings):
    mock_settings.return_value.model = "test"
    mock_settings.return_value.fast_model = "test"
    mock_settings.return_value.premium_model = "test"
    mock_settings.return_value.budget_limit = 5.0
    agent = ReporterAgent()
    assert agent.DEFAULT_TIER == "fast"


@patch("src.core.config.get_settings")
def test_reporter_system_prompt(mock_settings):
    mock_settings.return_value.model = "test"
    mock_settings.return_value.fast_model = "test"
    mock_settings.return_value.premium_model = "test"
    mock_settings.return_value.budget_limit = 5.0
    agent = ReporterAgent()
    prompt = agent._get_system_prompt()
    assert "report" in prompt.lower()


@pytest.mark.asyncio
@patch("src.core.config.get_settings")
async def test_reporter_execute(mock_settings):
    mock_settings.return_value.model = "test"
    mock_settings.return_value.fast_model = "test"
    mock_settings.return_value.premium_model = "test"
    mock_settings.return_value.budget_limit = 5.0

    agent = ReporterAgent()
    agent.ai.complete = AsyncMock(return_value="# Test Report\n\n2 passed, 1 failed")

    state = {
        "test_results": [{"name": "test_login", "status": "passed"}],
        "passed_count": 2,
        "failed_count": 1,
        "total_cost": 0.05,
    }
    result = await agent.execute(state)

    assert "report" in result
    assert "# Test Report" in result["report"]
    agent.ai.complete.assert_awaited_once()

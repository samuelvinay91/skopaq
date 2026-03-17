"""Tests for MCP tool implementations."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.mcp.tools import SkopaqTools
from src.storage.models import DiscoveryResult


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def tools():
    """SkopaqTools instance with mocked settings."""
    with patch("src.core.config.get_settings") as mock_settings:
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-haiku-4-5"
        mock_settings.return_value.premium_model = "claude-opus-4-5"
        mock_settings.return_value.budget_limit = 5.0
        return SkopaqTools()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestDiscoverTool:
    async def test_discover_tool(self, tools: SkopaqTools):
        """Mock AutoDiscoveryAgent and verify discover() returns a dict."""
        fake_result = DiscoveryResult(
            pages=[],
            flows=[{"name": "Login Flow"}],
            test_suggestions=[],
            app_url="http://localhost:3000",
            total_pages_crawled=3,
        )

        with patch("src.agents.auto_discovery.AutoDiscoveryAgent") as MockAgent:
            instance = AsyncMock()
            instance.discover = AsyncMock(return_value=fake_result)
            MockAgent.return_value = instance

            result = await tools.discover("http://localhost:3000")

        assert isinstance(result, dict)
        assert result["app_url"] == "http://localhost:3000"
        assert result["total_pages_crawled"] == 3
        assert len(result["flows"]) == 1
        assert result["flows"][0]["name"] == "Login Flow"


class TestGenerateTool:
    async def test_generate_tool(self, tools: SkopaqTools):
        """Mock TestPlannerAgent and verify generate() returns a list of dicts."""
        from src.storage.models import TestSpec, TestStep

        fake_specs = [
            TestSpec(
                id="test-1",
                name="Login Test",
                description="Test login flow",
                steps=[TestStep(action="goto", target="/login")],
                tags=["critical"],
            ),
        ]

        with patch("src.agents.test_planner.TestPlannerAgent") as MockPlanner:
            instance = AsyncMock()
            instance.plan = AsyncMock(return_value=fake_specs)
            MockPlanner.return_value = instance

            result = await tools.generate({"pages": [], "flows": []})

        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0]["id"] == "test-1"
        assert result[0]["name"] == "Login Test"
        assert len(result[0]["steps"]) == 1


class TestExportTool:
    async def test_export_tool(self, tools: SkopaqTools):
        """Real ExportEngine (no mock needed) — verify code is generated."""
        specs = [
            {
                "id": "test-login",
                "name": "Login Flow",
                "steps": [
                    {"action": "goto", "target": "/login"},
                    {"action": "fill", "target": "#email", "value": "user@example.com"},
                    {"action": "click", "target": "button[type=submit]"},
                ],
                "assertions": [
                    {"type": "url_contains", "expected": "/dashboard"},
                ],
            }
        ]

        result = await tools.export(specs, framework="playwright", language="python")

        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0]["success"] is True
        assert "page.goto" in result[0]["code"]
        assert result[0]["file_extension"] == ".py"


class TestRunTool:
    async def test_run_tool(self, tools: SkopaqTools):
        """Mock supervisor graph and verify the summary dict."""
        fake_result = {
            "task_complete": True,
            "passed_count": 2,
            "failed_count": 1,
            "total_cost": 0.05,
            "error": None,
        }

        with patch("src.orchestrator.supervisor.create_supervisor_graph") as mock_graph:
            compiled = AsyncMock()
            compiled.ainvoke = AsyncMock(return_value=fake_result)
            mock_graph.return_value = compiled

            result = await tools.run("http://localhost:3000")

        assert result["status"] == "completed"
        assert result["passed"] == 2
        assert result["failed"] == 1
        assert result["total_cost"] == 0.05


class TestStatusTool:
    async def test_status_no_runs(self, tools: SkopaqTools):
        """No previous run returns {'status': 'no_runs'}."""
        result = await tools.status()
        assert result == {"status": "no_runs"}

    async def test_status_after_run(self, tools: SkopaqTools):
        """After a run, status returns summary data."""
        tools._last_run = {
            "task_complete": True,
            "passed_count": 2,
            "failed_count": 0,
            "total_cost": 0.03,
        }
        result = await tools.status()
        assert result["status"] == "completed"
        assert result["passed"] == 2
        assert result["failed"] == 0


class TestHealTool:
    async def test_heal_no_previous_run(self, tools: SkopaqTools):
        """Heal with no previous run returns an error."""
        result = await tools.heal()
        assert "error" in result

    async def test_heal_with_test_id(self, tools: SkopaqTools):
        """Heal with a previous run and test_id returns heal_requested."""
        tools._last_run = {"task_complete": True}
        result = await tools.heal(test_id="test-42")
        assert result["status"] == "heal_requested"
        assert result["test_id"] == "test-42"

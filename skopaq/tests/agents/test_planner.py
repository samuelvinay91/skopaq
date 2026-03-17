"""Tests for TestPlannerAgent — discovery-to-specs generation."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.agents.test_planner import TestPlannerAgent
from src.storage.models import TestSpec


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ai_specs_response() -> str:
    """Fake AI response containing two test specs as a JSON array."""
    return json.dumps([
        {
            "id": "login-happy-path",
            "name": "Login happy path",
            "description": "Verify successful login with valid credentials",
            "steps": [
                {"action": "goto", "target": "/login"},
                {"action": "fill", "target": "#email", "value": "user@test.com"},
                {"action": "fill", "target": "#password", "value": "secret"},
                {"action": "click", "target": "button[type=submit]"},
            ],
            "assertions": [
                {"type": "url_matches", "expected": "/dashboard"},
                {"type": "element_visible", "target": ".welcome-message"},
            ],
            "tags": ["auth", "critical-path"],
        },
        {
            "id": "login-invalid-email",
            "name": "Login with invalid email",
            "description": "Error shown when email format is invalid",
            "steps": [
                {"action": "goto", "target": "/login"},
                {"action": "fill", "target": "#email", "value": "bad-email"},
                {"action": "click", "target": "button[type=submit]"},
            ],
            "assertions": [
                {"type": "element_visible", "target": ".error-message"},
            ],
            "tags": ["auth", "validation"],
        },
    ])


def _sample_discovery() -> dict:
    """Minimal discovery result dict."""
    return {
        "app_url": "http://localhost:3000",
        "pages": [
            {
                "url": "http://localhost:3000/login",
                "title": "Login",
                "elements": [
                    {"type": "input", "selector": "#email"},
                    {"type": "input", "selector": "#password"},
                    {"type": "button", "text": "Sign In"},
                ],
                "forms": [{"action": "/auth/login", "method": "POST"}],
                "links": ["/signup", "/forgot-password"],
            }
        ],
        "flows": [
            {"name": "User Login", "description": "Log in with credentials", "priority": "critical"}
        ],
        "test_suggestions": [],
        "total_pages_crawled": 1,
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestTestPlannerAgent:

    @patch("src.core.config.get_settings")
    def test_system_prompt(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = TestPlannerAgent()
        prompt = agent._get_system_prompt()
        assert "test architect" in prompt
        assert "JSON" in prompt

    @patch("src.core.config.get_settings")
    async def test_plan_generates_specs(self, mock_settings):
        """plan() calls AI and returns a list of TestSpec objects."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = TestPlannerAgent()
        agent.ai.complete = AsyncMock(return_value=_ai_specs_response())

        specs = await agent.plan(_sample_discovery())

        assert len(specs) == 2
        assert all(isinstance(s, TestSpec) for s in specs)

        # First spec
        assert specs[0].id == "login-happy-path"
        assert specs[0].name == "Login happy path"
        assert len(specs[0].steps) == 4
        assert specs[0].steps[0].action == "goto"
        assert specs[0].steps[0].target == "/login"
        assert len(specs[0].assertions) == 2
        assert specs[0].assertions[0].type == "url_matches"

        # Second spec
        assert specs[1].id == "login-invalid-email"
        assert len(specs[1].steps) == 3

    @patch("src.core.config.get_settings")
    async def test_plan_handles_empty_discovery(self, mock_settings):
        """An empty discovery (no pages/flows) still returns specs (or empty list)."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = TestPlannerAgent()
        # AI returns empty array
        agent.ai.complete = AsyncMock(return_value="[]")

        specs = await agent.plan({"pages": [], "flows": [], "app_url": ""})

        assert isinstance(specs, list)
        assert len(specs) == 0

    @patch("src.core.config.get_settings")
    async def test_plan_handles_dict_wrapper(self, mock_settings):
        """AI might return {tests: [...]} instead of a bare array."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = TestPlannerAgent()
        wrapped = json.dumps({
            "tests": [
                {
                    "id": "t1",
                    "name": "Test One",
                    "description": "desc",
                    "steps": [{"action": "goto", "target": "/"}],
                    "assertions": [],
                    "tags": [],
                }
            ]
        })
        agent.ai.complete = AsyncMock(return_value=wrapped)

        specs = await agent.plan(_sample_discovery())
        assert len(specs) == 1
        assert specs[0].id == "t1"

    @patch("src.core.config.get_settings")
    async def test_plan_handles_markdown_fence(self, mock_settings):
        """AI response wrapped in ```json ... ``` is handled gracefully."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = TestPlannerAgent()
        fenced = '```json\n' + _ai_specs_response() + '\n```'
        agent.ai.complete = AsyncMock(return_value=fenced)

        specs = await agent.plan(_sample_discovery())
        assert len(specs) == 2

    @patch("src.core.config.get_settings")
    async def test_plan_handles_invalid_json(self, mock_settings):
        """Unparseable AI output returns an empty list instead of crashing."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = TestPlannerAgent()
        agent.ai.complete = AsyncMock(return_value="This is not JSON at all.")

        specs = await agent.plan(_sample_discovery())
        assert specs == []

    @patch("src.core.config.get_settings")
    async def test_execute_updates_state(self, mock_settings):
        """execute() pulls discovery from state and writes test_specs."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = TestPlannerAgent()
        agent.ai.complete = AsyncMock(return_value=_ai_specs_response())

        state = {"discovery": _sample_discovery()}
        updated = await agent.execute(state)

        assert "test_specs" in updated
        assert len(updated["test_specs"]) == 2
        # Each item should be a dict (serialised TestSpec)
        assert isinstance(updated["test_specs"][0], dict)
        assert updated["test_specs"][0]["id"] == "login-happy-path"

    @patch("src.core.config.get_settings")
    async def test_execute_error_without_discovery(self, mock_settings):
        """execute() sets error when discovery data is missing from state."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = TestPlannerAgent()
        state = await agent.execute({})

        assert "error" in state
        assert "discovery" in state["error"].lower()

    @patch("src.core.config.get_settings")
    async def test_specs_have_correct_structure(self, mock_settings):
        """Verify that to_dict() output from generated specs has all expected keys."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = TestPlannerAgent()
        agent.ai.complete = AsyncMock(return_value=_ai_specs_response())

        specs = await agent.plan(_sample_discovery())
        d = specs[0].to_dict()

        for key in ("id", "name", "description", "steps", "assertions", "tags"):
            assert key in d, f"Missing key: {key}"

        # Steps are dicts with at least action + target
        assert d["steps"][0]["action"] == "goto"
        assert d["steps"][0]["target"] == "/login"

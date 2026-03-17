"""Tests for BaseAgent — abstract interface and _call_ai delegation."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from src.agents.base import BaseAgent


# ---------------------------------------------------------------------------
# Concrete subclasses for testing
# ---------------------------------------------------------------------------


class ConcreteAgent(BaseAgent):
    def _get_system_prompt(self) -> str:
        return "You are a test agent."

    async def execute(self, state: dict) -> dict:
        response = await self._call_ai(
            messages=[{"role": "user", "content": "test"}],
        )
        state["result"] = response
        return state


class FastAgent(BaseAgent):
    DEFAULT_TIER = "fast"

    def _get_system_prompt(self) -> str:
        return "You are a fast agent."

    async def execute(self, state: dict) -> dict:
        return state


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mock_settings(mock):
    """Configure mock settings with multi-model fields."""
    mock.return_value.model = "claude-sonnet-4-5"
    mock.return_value.fast_model = "claude-haiku-4-5"
    mock.return_value.premium_model = "claude-opus-4-5"
    mock.return_value.budget_limit = 5.0


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_agent_cannot_instantiate_abstract():
    """BaseAgent itself cannot be instantiated — both abstract methods required."""
    with pytest.raises(TypeError, match="abstract method"):
        BaseAgent()  # type: ignore[abstract]


@patch("src.core.config.get_settings")
def test_concrete_agent_has_system_prompt(mock_settings):
    """A concrete subclass returns a system prompt string."""
    _mock_settings(mock_settings)
    agent = ConcreteAgent()
    assert agent._get_system_prompt() == "You are a test agent."


@patch("src.core.config.get_settings")
async def test_agent_call_ai(mock_settings):
    """_call_ai delegates to AIClient.complete() with correct arguments."""
    _mock_settings(mock_settings)

    agent = ConcreteAgent()
    agent.ai.complete = AsyncMock(return_value="AI says hello")

    result = await agent._call_ai(
        messages=[{"role": "user", "content": "hello"}],
        max_tokens=1024,
        temperature=0.5,
    )

    assert result == "AI says hello"
    agent.ai.complete.assert_awaited_once_with(
        messages=[{"role": "user", "content": "hello"}],
        system="You are a test agent.",
        tier="standard",
        max_tokens=1024,
        temperature=0.5,
        images=None,
        json_mode=False,
    )


@patch("src.core.config.get_settings")
async def test_agent_call_ai_custom_system(mock_settings):
    """_call_ai uses a custom system prompt when provided."""
    _mock_settings(mock_settings)

    agent = ConcreteAgent()
    agent.ai.complete = AsyncMock(return_value="custom response")

    await agent._call_ai(
        messages=[{"role": "user", "content": "test"}],
        system="Custom system prompt",
    )

    agent.ai.complete.assert_awaited_once_with(
        messages=[{"role": "user", "content": "test"}],
        system="Custom system prompt",
        tier="standard",
        max_tokens=4096,
        temperature=0.0,
        images=None,
        json_mode=False,
    )


@patch("src.core.config.get_settings")
async def test_agent_call_ai_with_tier(mock_settings):
    """_call_ai passes tier to AIClient.complete()."""
    _mock_settings(mock_settings)

    agent = ConcreteAgent()
    agent.ai.complete = AsyncMock(return_value="fast response")

    await agent._call_ai(
        messages=[{"role": "user", "content": "test"}],
        tier="fast",
    )

    call_kwargs = agent.ai.complete.call_args[1]
    assert call_kwargs["tier"] == "fast"


@patch("src.core.config.get_settings")
async def test_agent_default_tier(mock_settings):
    """FastAgent uses DEFAULT_TIER='fast' without explicit tier."""
    _mock_settings(mock_settings)

    agent = FastAgent()
    agent.ai.complete = AsyncMock(return_value="fast default")

    await agent._call_ai(
        messages=[{"role": "user", "content": "test"}],
    )

    call_kwargs = agent.ai.complete.call_args[1]
    assert call_kwargs["tier"] == "fast"


@patch("src.core.config.get_settings")
async def test_agent_execute_delegates(mock_settings):
    """ConcreteAgent.execute() calls _call_ai and updates state."""
    _mock_settings(mock_settings)

    agent = ConcreteAgent()
    agent.ai.complete = AsyncMock(return_value="executed result")

    state = {"existing_key": "value"}
    updated = await agent.execute(state)

    assert updated["result"] == "executed result"
    assert updated["existing_key"] == "value"


@patch("src.core.config.get_settings")
def test_agent_uses_provided_model(mock_settings):
    """Constructor uses explicit model over settings default."""
    _mock_settings(mock_settings)

    agent = ConcreteAgent(model="claude-opus-4-5")
    assert agent.ai.model == "claude-opus-4-5"


@patch("src.core.config.get_settings")
def test_agent_falls_back_to_settings(mock_settings):
    """Constructor uses settings when model not provided."""
    _mock_settings(mock_settings)

    agent = ConcreteAgent()
    assert agent.ai.model == "claude-sonnet-4-5"
    assert agent.ai.fast_model == "claude-haiku-4-5"
    assert agent.ai.premium_model == "claude-opus-4-5"

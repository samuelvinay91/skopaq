"""Tests for BaseAgent — abstract interface and _call_ai delegation."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from src.agents.base import BaseAgent


# ---------------------------------------------------------------------------
# Concrete subclass for testing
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
    mock_settings.return_value.anthropic_api_key = "sk-ant-test"
    mock_settings.return_value.model = "claude-sonnet-4-5"

    agent = ConcreteAgent()
    assert agent._get_system_prompt() == "You are a test agent."


@patch("src.core.config.get_settings")
async def test_agent_call_ai(mock_settings):
    """_call_ai delegates to AIClient.complete() with correct arguments."""
    mock_settings.return_value.anthropic_api_key = "sk-ant-test"
    mock_settings.return_value.model = "claude-sonnet-4-5"

    agent = ConcreteAgent()

    # Replace AIClient.complete with an async mock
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
        max_tokens=1024,
        temperature=0.5,
        images=None,
        json_mode=False,
    )


@patch("src.core.config.get_settings")
async def test_agent_call_ai_custom_system(mock_settings):
    """_call_ai uses a custom system prompt when provided."""
    mock_settings.return_value.anthropic_api_key = "sk-ant-test"
    mock_settings.return_value.model = "claude-sonnet-4-5"

    agent = ConcreteAgent()
    agent.ai.complete = AsyncMock(return_value="custom response")

    await agent._call_ai(
        messages=[{"role": "user", "content": "test"}],
        system="Custom system prompt",
    )

    agent.ai.complete.assert_awaited_once_with(
        messages=[{"role": "user", "content": "test"}],
        system="Custom system prompt",
        max_tokens=4096,
        temperature=0.0,
        images=None,
        json_mode=False,
    )


@patch("src.core.config.get_settings")
async def test_agent_execute_delegates(mock_settings):
    """ConcreteAgent.execute() calls _call_ai and updates state."""
    mock_settings.return_value.anthropic_api_key = "sk-ant-test"
    mock_settings.return_value.model = "claude-sonnet-4-5"

    agent = ConcreteAgent()
    agent.ai.complete = AsyncMock(return_value="executed result")

    state = {"existing_key": "value"}
    updated = await agent.execute(state)

    assert updated["result"] == "executed result"
    assert updated["existing_key"] == "value"


@patch("src.core.config.get_settings")
def test_agent_uses_provided_api_key_and_model(mock_settings):
    """Constructor uses explicit api_key/model over settings defaults."""
    mock_settings.return_value.anthropic_api_key = "sk-ant-default"
    mock_settings.return_value.model = "claude-haiku-4-5"

    agent = ConcreteAgent(api_key="sk-ant-custom", model="claude-opus-4-5")

    assert agent.ai.model == "claude-opus-4-5"
    # The AIClient was created with the custom key (verify via client attribute)
    assert agent.ai.client.api_key == "sk-ant-custom"


@patch("src.core.config.get_settings")
def test_agent_falls_back_to_settings(mock_settings):
    """Constructor uses settings when api_key/model not provided."""
    mock_settings.return_value.anthropic_api_key = "sk-ant-from-settings"
    mock_settings.return_value.model = "claude-haiku-4-5"

    agent = ConcreteAgent()

    assert agent.ai.model == "claude-haiku-4-5"

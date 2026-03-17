"""Tests for BaseAgent — abstract interface, _call_ai, reflexion, planning, communication."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.agents.base import BaseAgent
from src.agents.communication import AgentBus, AgentResponse


@pytest.fixture(autouse=True)
def _reset_bus():
    """Reset the agent bus singleton between tests."""
    AgentBus.reset()
    yield
    AgentBus.reset()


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


# ---------------------------------------------------------------------------
# Reflexion tests
# ---------------------------------------------------------------------------


@patch("src.core.config.get_settings")
async def test_reflexion_passes_on_first_try(mock_settings):
    """If critique gives quality >= threshold, no refinement happens."""
    _mock_settings(mock_settings)
    agent = ConcreteAgent()

    call_count = 0

    async def mock_complete(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return "Initial good response"
        # Critique call
        return json.dumps({
            "quality_score": 0.95,
            "issues": [],
            "strengths": ["complete", "correct"],
        })

    agent.ai.complete = mock_complete

    result = await agent._call_ai_with_reflexion(
        messages=[{"role": "user", "content": "test"}],
        quality_threshold=0.8,
        max_refinements=2,
    )

    assert result == "Initial good response"
    assert call_count == 2  # initial + critique only, no refinement


@patch("src.core.config.get_settings")
async def test_reflexion_refines_when_low_quality(mock_settings):
    """If critique gives quality < threshold, response is refined."""
    _mock_settings(mock_settings)
    agent = ConcreteAgent()

    call_count = 0

    async def mock_complete(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return "Bad initial response"
        elif call_count == 2:
            # First critique — low quality
            return json.dumps({
                "quality_score": 0.3,
                "issues": ["incomplete", "missing details"],
                "strengths": [],
            })
        elif call_count == 3:
            return "Refined better response"
        else:
            # Second critique — good quality
            return json.dumps({
                "quality_score": 0.9,
                "issues": [],
                "strengths": ["complete"],
            })

    agent.ai.complete = mock_complete

    result = await agent._call_ai_with_reflexion(
        messages=[{"role": "user", "content": "test"}],
        quality_threshold=0.8,
        max_refinements=2,
    )

    # Should have refined at least once
    assert call_count >= 3


@patch("src.core.config.get_settings")
async def test_reflexion_respects_max_refinements(mock_settings):
    """Reflexion stops after max_refinements even if quality stays low."""
    _mock_settings(mock_settings)
    agent = ConcreteAgent()

    call_count = 0

    async def mock_complete(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count % 2 == 1:
            return f"Response attempt {call_count}"
        return json.dumps({
            "quality_score": 0.1,
            "issues": ["still bad"],
            "strengths": [],
        })

    agent.ai.complete = mock_complete

    result = await agent._call_ai_with_reflexion(
        messages=[{"role": "user", "content": "test"}],
        quality_threshold=0.99,
        max_refinements=1,
    )

    # 1 initial + 1 critique + 1 refinement + 1 critique = 4 max
    assert call_count <= 4


# ---------------------------------------------------------------------------
# Multi-step planning tests
# ---------------------------------------------------------------------------


@patch("src.core.config.get_settings")
async def test_plan_and_execute_decomposes(mock_settings):
    """_plan_and_execute decomposes task into steps and runs each."""
    _mock_settings(mock_settings)
    agent = ConcreteAgent()

    call_count = 0

    async def mock_complete(**kwargs):
        nonlocal call_count
        call_count += 1
        messages = kwargs.get("messages", [])
        content = messages[-1].get("content", "") if messages else ""

        if "Decompose" in content:
            return json.dumps({
                "steps": [
                    {"step": 1, "description": "Analyze inputs"},
                    {"step": 2, "description": "Process data"},
                ]
            })
        elif "Synthesize" in content:
            return "Final synthesized result"
        else:
            return f"Step result for call {call_count}"

    agent.ai.complete = mock_complete

    result = await agent._plan_and_execute(
        task="Do something complex",
        max_steps=5,
    )

    assert result["step_count"] == 2
    assert len(result["steps"]) == 2
    assert result["final_result"] == "Final synthesized result"


@patch("src.core.config.get_settings")
async def test_plan_and_execute_empty_plan(mock_settings):
    """If decomposition returns no steps, result is empty."""
    _mock_settings(mock_settings)
    agent = ConcreteAgent()

    async def mock_complete(**kwargs):
        return json.dumps({"steps": []})

    agent.ai.complete = mock_complete

    result = await agent._plan_and_execute(task="Trivial task")
    assert result["step_count"] == 0
    assert result["steps"] == []


@patch("src.core.config.get_settings")
async def test_plan_and_execute_passes_context(mock_settings):
    """Context dict is forwarded to each step execution."""
    _mock_settings(mock_settings)
    agent = ConcreteAgent()

    seen_contents = []

    async def mock_complete(**kwargs):
        messages = kwargs.get("messages", [])
        content = messages[-1].get("content", "") if messages else ""
        seen_contents.append(content)

        if "Decompose" in content:
            return json.dumps({
                "steps": [{"step": 1, "description": "Do thing"}]
            })
        elif "Synthesize" in content:
            return "done"
        else:
            return "step done"

    agent.ai.complete = mock_complete

    await agent._plan_and_execute(
        task="Test task",
        context={"key": "value"},
    )

    # The step execution should include the context
    step_content = [c for c in seen_contents if "Additional context" in c]
    assert len(step_content) >= 1
    assert '"key": "value"' in step_content[0]


# ---------------------------------------------------------------------------
# Inter-agent communication tests
# ---------------------------------------------------------------------------


@patch("src.core.config.get_settings")
def test_agent_registers_on_bus(mock_settings):
    """Agent registers itself on the bus at construction time."""
    _mock_settings(mock_settings)

    agent = ConcreteAgent()
    bus = AgentBus.get()
    assert "ConcreteAgent" in bus.registered_agents


@patch("src.core.config.get_settings")
async def test_send_to_agent(mock_settings):
    """_send_to_agent routes through the bus to the target agent."""
    _mock_settings(mock_settings)

    sender = ConcreteAgent()

    # Create a responder agent
    class ResponderAgent(BaseAgent):
        def _get_system_prompt(self):
            return ""

        async def execute(self, state):
            return state

        async def _handle_bus_message(self, msg):
            return AgentResponse(
                from_agent="ResponderAgent",
                success=True,
                payload={"echo": msg.payload.get("data")},
            )

    responder = ResponderAgent()

    result = await sender._send_to_agent(
        to_agent="ResponderAgent",
        topic="test",
        payload={"data": "hello"},
    )

    assert result == {"echo": "hello"}


@patch("src.core.config.get_settings")
async def test_send_to_unregistered_agent(mock_settings):
    """_send_to_agent returns error when target doesn't exist."""
    _mock_settings(mock_settings)
    agent = ConcreteAgent()

    result = await agent._send_to_agent(
        to_agent="GhostAgent",
        topic="test",
        payload={},
    )

    assert "error" in result


@patch("src.core.config.get_settings")
async def test_broadcast_from_agent(mock_settings):
    """_broadcast sends to all topic subscribers."""
    _mock_settings(mock_settings)
    agent = ConcreteAgent()
    bus = AgentBus.get()

    received = []

    async def listener(msg):
        received.append(msg.payload)
        return AgentResponse(from_agent="listener", success=True)

    bus.subscribe("events", listener)

    await agent._broadcast(
        topic="events",
        payload={"event": "test_passed"},
    )

    assert len(received) == 1
    assert received[0]["event"] == "test_passed"


@patch("src.core.config.get_settings")
async def test_query_all_agents(mock_settings):
    """_query_all_agents collects responses from all registered agents."""
    _mock_settings(mock_settings)

    agent_a = ConcreteAgent()

    class VoterAgent(BaseAgent):
        AGENT_NAME = "Voter"

        def _get_system_prompt(self):
            return ""

        async def execute(self, state):
            return state

        async def _handle_bus_message(self, msg):
            return AgentResponse(
                from_agent="Voter",
                success=True,
                payload={"vote": "yes"},
            )

    voter = VoterAgent()

    results = await agent_a._query_all_agents(
        topic="poll",
        payload={"question": "agree?"},
    )

    # Should get response from Voter (not from ConcreteAgent itself)
    assert len(results) >= 1
    voter_responses = [r for r in results if r.get("agent") == "Voter"]
    assert len(voter_responses) == 1
    assert voter_responses[0]["vote"] == "yes"


# ---------------------------------------------------------------------------
# parse_json_safe utility
# ---------------------------------------------------------------------------


def test_parse_json_safe_valid():
    assert BaseAgent._parse_json_safe('{"a": 1}', {}) == {"a": 1}


def test_parse_json_safe_with_fences():
    text = '```json\n{"a": 1}\n```'
    assert BaseAgent._parse_json_safe(text, {}) == {"a": 1}


def test_parse_json_safe_embedded_object():
    text = 'Some text {"a": 1} more text'
    assert BaseAgent._parse_json_safe(text, {}) == {"a": 1}


def test_parse_json_safe_fallback():
    assert BaseAgent._parse_json_safe("not json", {"default": True}) == {"default": True}

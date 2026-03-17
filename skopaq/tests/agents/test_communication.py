"""Tests for AgentBus — inter-agent communication."""
from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from src.agents.communication import AgentBus, AgentMessage, AgentResponse


@pytest.fixture(autouse=True)
def _reset_bus():
    """Reset the singleton bus before each test."""
    AgentBus.reset()
    yield
    AgentBus.reset()


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def test_get_singleton():
    """AgentBus.get() returns the same instance."""
    a = AgentBus.get()
    b = AgentBus.get()
    assert a is b


def test_reset_creates_new_instance():
    """AgentBus.reset() clears the singleton."""
    a = AgentBus.get()
    AgentBus.reset()
    b = AgentBus.get()
    assert a is not b


async def test_register_and_list():
    """Registered agents appear in registered_agents."""
    bus = AgentBus.get()

    async def handler(msg):
        return AgentResponse(from_agent="A", success=True)

    bus.register("AgentA", handler)
    assert "AgentA" in bus.registered_agents


async def test_unregister():
    """Unregistered agents are removed."""
    bus = AgentBus.get()

    async def handler(msg):
        return None

    bus.register("AgentA", handler)
    bus.unregister("AgentA")
    assert "AgentA" not in bus.registered_agents


# ---------------------------------------------------------------------------
# Request-Response
# ---------------------------------------------------------------------------


async def test_request_success():
    """Request to a registered agent returns its response."""
    bus = AgentBus.get()

    async def handler(msg: AgentMessage) -> AgentResponse:
        return AgentResponse(
            from_agent="Responder",
            success=True,
            payload={"answer": msg.payload.get("question", "")},
        )

    bus.register("Responder", handler)

    response = await bus.request(
        from_agent="Sender",
        to_agent="Responder",
        topic="ask",
        payload={"question": "42"},
    )

    assert response.success
    assert response.payload["answer"] == "42"


async def test_request_to_unregistered_agent():
    """Request to an unregistered agent returns an error."""
    bus = AgentBus.get()

    response = await bus.request(
        from_agent="Sender",
        to_agent="NonExistent",
        topic="ask",
        payload={},
    )

    assert not response.success
    assert "not registered" in response.error


async def test_request_handler_exception():
    """If a handler raises, request returns an error response."""
    bus = AgentBus.get()

    async def failing_handler(msg):
        raise ValueError("Handler broke")

    bus.register("Failer", failing_handler)

    response = await bus.request(
        from_agent="Sender",
        to_agent="Failer",
        topic="test",
        payload={},
    )

    assert not response.success
    assert "Handler broke" in response.error


async def test_request_timeout():
    """If a handler takes too long, request times out."""
    bus = AgentBus.get()

    async def slow_handler(msg):
        await asyncio.sleep(5)
        return AgentResponse(from_agent="Slow", success=True)

    bus.register("Slow", slow_handler)

    response = await bus.request(
        from_agent="Sender",
        to_agent="Slow",
        topic="test",
        payload={},
        timeout=0.1,
    )

    assert not response.success
    assert "Timeout" in response.error


# ---------------------------------------------------------------------------
# Broadcast
# ---------------------------------------------------------------------------


async def test_broadcast_to_subscribers():
    """Broadcast reaches all topic subscribers."""
    bus = AgentBus.get()
    received = []

    async def sub1(msg: AgentMessage):
        received.append("sub1")
        return AgentResponse(from_agent="Sub1", success=True)

    async def sub2(msg: AgentMessage):
        received.append("sub2")
        return AgentResponse(from_agent="Sub2", success=True)

    bus.subscribe("news", sub1)
    bus.subscribe("news", sub2)

    responses = await bus.broadcast(
        from_agent="Publisher",
        topic="news",
        payload={"headline": "test"},
    )

    assert len(responses) == 2
    assert all(r.success for r in responses)
    assert set(received) == {"sub1", "sub2"}


async def test_broadcast_no_subscribers():
    """Broadcast to a topic with no subscribers returns empty list."""
    bus = AgentBus.get()

    responses = await bus.broadcast(
        from_agent="Publisher",
        topic="empty_topic",
        payload={},
    )

    assert responses == []


async def test_broadcast_handles_subscriber_errors():
    """Broadcast returns error responses for failing subscribers."""
    bus = AgentBus.get()

    async def good_sub(msg):
        return AgentResponse(from_agent="Good", success=True)

    async def bad_sub(msg):
        raise RuntimeError("broken subscriber")

    bus.subscribe("mixed", good_sub)
    bus.subscribe("mixed", bad_sub)

    responses = await bus.broadcast(
        from_agent="Publisher",
        topic="mixed",
        payload={},
    )

    assert len(responses) == 2
    successes = [r for r in responses if r.success]
    failures = [r for r in responses if not r.success]
    assert len(successes) == 1
    assert len(failures) == 1


# ---------------------------------------------------------------------------
# Query all agents
# ---------------------------------------------------------------------------


async def test_query_agents():
    """query_agents sends to all agents except the sender."""
    bus = AgentBus.get()

    async def handler_a(msg):
        return AgentResponse(from_agent="A", success=True, payload={"vote": "yes"})

    async def handler_b(msg):
        return AgentResponse(from_agent="B", success=True, payload={"vote": "no"})

    bus.register("A", handler_a)
    bus.register("B", handler_b)

    responses = await bus.query_agents(
        from_agent="A",
        topic="poll",
        payload={"question": "agree?"},
    )

    # Only B should respond (A is the sender)
    assert len(responses) == 1
    assert responses[0].from_agent == "B"
    assert responses[0].payload["vote"] == "no"

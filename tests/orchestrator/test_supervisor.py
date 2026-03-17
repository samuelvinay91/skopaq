"""Tests for LangGraph supervisor."""
import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from src.orchestrator.supervisor import (
    SupervisorState,
    create_supervisor_graph,
    create_initial_state,
    route_to_agent,
)


def test_create_initial_state():
    state = create_initial_state(app_url="http://localhost:3000")
    assert state["app_url"] == "http://localhost:3000"
    assert state["task_complete"] is False
    assert state["current_phase"] == "discovery"
    assert state["iteration"] == 0


def test_route_to_agent_routes_correctly():
    state = {
        "next_agent": "auto_discovery",
        "task_complete": False,
    }
    result = route_to_agent(state)
    assert result == "auto_discovery"


def test_route_to_agent_ends_when_complete():
    state = {
        "next_agent": None,
        "task_complete": True,
    }
    result = route_to_agent(state)
    assert result == "end"


def test_route_to_agent_ends_on_none():
    state = {
        "next_agent": None,
        "task_complete": False,
    }
    result = route_to_agent(state)
    assert result == "end"


def test_create_supervisor_graph():
    with patch("src.core.config.get_settings") as mock:
        mock.return_value.model = "test"
        mock.return_value.fast_model = "test"
        mock.return_value.premium_model = "test"
        mock.return_value.budget_limit = 5.0
        graph = create_supervisor_graph()
        assert graph is not None

"""Tests for LangGraph supervisor."""
import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from src.orchestrator.supervisor import (
    SupervisorState,
    create_supervisor_graph,
    create_initial_state,
    route_to_agent,
    supervisor_node,
)


def test_create_initial_state():
    state = create_initial_state(app_url="http://localhost:3000")
    assert state["app_url"] == "http://localhost:3000"
    assert state["task_complete"] is False
    assert state["current_phase"] == "discovery"
    assert state["iteration"] == 0
    assert state["auth_config"] is None


def test_create_initial_state_with_auth():
    auth = {"auth_type": "form", "username": "admin", "password": "pass"}
    state = create_initial_state(app_url="http://localhost:3000", auth_config=auth)
    assert state["auth_config"]["auth_type"] == "form"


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


def test_route_to_agent_routes_to_auth():
    state = {
        "next_agent": "auth",
        "task_complete": False,
    }
    result = route_to_agent(state)
    assert result == "auth"


def test_create_supervisor_graph():
    with patch("src.core.config.get_settings") as mock:
        mock.return_value.model = "test"
        mock.return_value.fast_model = "test"
        mock.return_value.premium_model = "test"
        mock.return_value.budget_limit = 5.0
        graph = create_supervisor_graph()
        assert graph is not None


# ---------------------------------------------------------------------------
# Supervisor routing with auth
# ---------------------------------------------------------------------------


class TestSupervisorAuthRouting:
    @pytest.mark.asyncio
    async def test_routes_to_auth_after_discovery_when_auth_present(self):
        """After discovery, if auth_config has credentials, route to auth."""
        state = create_initial_state(
            app_url="http://localhost:3000",
            auth_config={"auth_type": "form", "username": "u", "password": "p"},
        )
        # Simulate discovery completed
        state["discovery"] = {"pages": [], "flows": []}
        state["current_phase"] = "discovery"

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["current_phase"] == "auth"
        assert result["next_agent"] == "auth"

    @pytest.mark.asyncio
    async def test_skips_auth_when_no_auth_config(self):
        """Without auth_config, go directly to parallel analysis + planning."""
        state = create_initial_state(app_url="http://localhost:3000")
        state["discovery"] = {"pages": [], "flows": []}
        state["current_phase"] = "discovery"

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["current_phase"] == "analysis_and_planning"
        assert result["next_agent"] == "analyze_and_plan"

    @pytest.mark.asyncio
    async def test_skips_auth_when_already_authenticated(self):
        """If storage_state already present, skip auth phase."""
        state = create_initial_state(
            app_url="http://localhost:3000",
            auth_config={
                "auth_type": "form",
                "storage_state": {"cookies": [{"name": "sid", "value": "x"}]},
            },
        )
        state["discovery"] = {"pages": [], "flows": []}
        state["current_phase"] = "discovery"

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["current_phase"] == "analysis_and_planning"

    @pytest.mark.asyncio
    async def test_auth_phase_transitions_to_analysis_and_planning(self):
        """After auth completes, move to parallel analysis + planning."""
        state = create_initial_state(
            app_url="http://localhost:3000",
            auth_config={"auth_type": "form"},
        )
        state["current_phase"] = "auth"

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["current_phase"] == "analysis_and_planning"
        assert result["next_agent"] == "analyze_and_plan"

    @pytest.mark.asyncio
    async def test_skips_auth_when_type_none(self):
        """auth_type=none should skip to parallel analysis + planning."""
        state = create_initial_state(
            app_url="http://localhost:3000",
            auth_config={"auth_type": "none"},
        )
        state["discovery"] = {"pages": [], "flows": []}
        state["current_phase"] = "discovery"

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["current_phase"] == "analysis_and_planning"


# ---------------------------------------------------------------------------
# Deep discovery phases
# ---------------------------------------------------------------------------


class TestSupervisorDeepDiscovery:
    def test_supervisor_state_has_exploration_fields(self):
        """SupervisorState should have exploration_graph and related fields."""
        state = create_initial_state("https://example.com")
        assert "exploration_graph" in state
        assert "interaction_mode" in state
        assert state["exploration_graph"] is None
        assert state["interaction_mode"] == "autonomous"

    @pytest.mark.asyncio
    async def test_supervisor_deep_discovery_phases(self):
        """Supervisor should route through deep discovery phases."""
        state = create_initial_state("https://example.com")
        state["discovery"] = {"pages": [{"url": "https://example.com"}]}
        state["exploration_graph"] = {"app_url": "https://example.com", "nodes": [], "edges": []}
        state["current_phase"] = "discovery"

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["current_phase"] in ("deep_exploration", "analysis_and_planning", "auth")

    @pytest.mark.asyncio
    async def test_deep_exploration_routes_to_workflow_synthesis(self):
        """After deep_exploration, supervisor should route to workflow_synthesis."""
        state = create_initial_state("https://example.com")
        state["current_phase"] = "deep_exploration"

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["current_phase"] == "workflow_synthesis"
        assert result["next_agent"] == "workflow_synthesis"

    @pytest.mark.asyncio
    async def test_workflow_synthesis_routes_to_execution(self):
        """After workflow_synthesis, supervisor should route to execution."""
        state = create_initial_state("https://example.com")
        state["current_phase"] = "workflow_synthesis"

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["current_phase"] == "execution"
        assert result["next_agent"] == "ui_tester"

    @pytest.mark.asyncio
    async def test_reporting_routes_to_feedback_when_graph_present(self):
        """After reporting, route to feedback if exploration_graph exists."""
        state = create_initial_state("https://example.com")
        state["current_phase"] = "reporting"
        state["exploration_graph"] = {"app_url": "https://example.com", "nodes": [], "edges": []}

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["current_phase"] == "feedback"
        assert result["next_agent"] == "feedback"

    @pytest.mark.asyncio
    async def test_reporting_ends_when_no_graph(self):
        """After reporting without exploration_graph, pipeline should end."""
        state = create_initial_state("https://example.com")
        state["current_phase"] = "reporting"

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["task_complete"] is True
        assert result["next_agent"] is None

    @pytest.mark.asyncio
    async def test_feedback_ends_pipeline(self):
        """After feedback, pipeline should end."""
        state = create_initial_state("https://example.com")
        state["current_phase"] = "feedback"

        with patch("src.dashboard.state.update_from_supervisor_state"):
            result = await supervisor_node(state)

        assert result["task_complete"] is True
        assert result["next_agent"] is None

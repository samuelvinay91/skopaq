"""LangGraph supervisor — routes to 7 agent nodes based on pipeline phase."""
from __future__ import annotations

from typing import Annotated, TypedDict

from langgraph.graph import StateGraph, END
from langgraph.graph.message import add_messages

import structlog

logger = structlog.get_logger()


class SupervisorState(TypedDict):
    """State for the Skopaq supervisor graph."""
    messages: Annotated[list, add_messages]
    next_agent: str | None
    task_complete: bool
    results: dict
    current_phase: str  # discovery, planning, execution, healing, reporting
    iteration: int
    app_url: str | None
    test_plan: list[dict] | None
    test_results: list[dict] | None
    failures: list[dict] | None
    passed_count: int
    failed_count: int
    total_cost: float
    error: str | None


def create_initial_state(app_url: str) -> SupervisorState:
    """Factory for initial supervisor state."""
    return SupervisorState(
        messages=[],
        next_agent="auto_discovery",
        task_complete=False,
        results={},
        current_phase="discovery",
        iteration=0,
        app_url=app_url,
        test_plan=None,
        test_results=None,
        failures=None,
        passed_count=0,
        failed_count=0,
        total_cost=0.0,
        error=None,
    )


# --- Agent wrapper nodes ---

async def supervisor_node(state: SupervisorState) -> SupervisorState:
    """Supervisor decides which agent runs next based on current phase."""
    phase = state["current_phase"]
    iteration = state["iteration"]

    # Simple phase-based routing
    if phase == "discovery" and state.get("test_plan") is None:
        state["next_agent"] = "auto_discovery"
    elif phase == "discovery":
        state["current_phase"] = "planning"
        state["next_agent"] = "test_planner"
    elif phase == "planning" and state.get("test_plan"):
        state["current_phase"] = "execution"
        state["next_agent"] = "ui_tester"
    elif phase == "execution" and state.get("failures"):
        state["current_phase"] = "healing"
        state["next_agent"] = "self_healer"
    elif phase == "healing":
        state["current_phase"] = "reporting"
        state["next_agent"] = "reporter"
    elif phase == "reporting":
        state["task_complete"] = True
        state["next_agent"] = None
    else:
        state["current_phase"] = "reporting"
        state["next_agent"] = "reporter"

    state["iteration"] = iteration + 1
    logger.info(
        "supervisor_route",
        phase=state["current_phase"],
        next_agent=state["next_agent"],
        iteration=state["iteration"],
    )
    return state


async def auto_discovery_node(state: SupervisorState) -> SupervisorState:
    """Run AutoDiscoveryAgent."""
    from src.agents import AutoDiscoveryAgent
    agent = AutoDiscoveryAgent()
    return await agent.execute(state)


async def test_planner_node(state: SupervisorState) -> SupervisorState:
    """Run TestPlannerAgent."""
    from src.agents import TestPlannerAgent
    agent = TestPlannerAgent()
    return await agent.execute(state)


async def nlp_test_creator_node(state: SupervisorState) -> SupervisorState:
    """Run NLPTestCreator."""
    from src.agents import NLPTestCreator
    agent = NLPTestCreator()
    return await agent.execute(state)


async def ui_tester_node(state: SupervisorState) -> SupervisorState:
    """Run UITesterAgent."""
    from src.agents import UITesterAgent
    agent = UITesterAgent()
    return await agent.execute(state)


async def api_tester_node(state: SupervisorState) -> SupervisorState:
    """Run APITesterAgent."""
    from src.agents import APITesterAgent
    agent = APITesterAgent()
    return await agent.execute(state)


async def self_healer_node(state: SupervisorState) -> SupervisorState:
    """Run SelfHealerAgent."""
    from src.agents import SelfHealerAgent
    agent = SelfHealerAgent()
    return await agent.execute(state)


async def reporter_node(state: SupervisorState) -> SupervisorState:
    """Run ReporterAgent."""
    from src.agents import ReporterAgent
    agent = ReporterAgent()
    return await agent.execute(state)


# --- Graph construction ---

AGENT_NODES = {
    "auto_discovery": auto_discovery_node,
    "test_planner": test_planner_node,
    "nlp_test_creator": nlp_test_creator_node,
    "ui_tester": ui_tester_node,
    "api_tester": api_tester_node,
    "self_healer": self_healer_node,
    "reporter": reporter_node,
}


def route_to_agent(state: SupervisorState) -> str:
    """Conditional edge — route to named agent or END."""
    next_agent = state.get("next_agent")
    if state.get("task_complete") or next_agent is None:
        return "end"
    return next_agent


def create_supervisor_graph():
    """Build and compile the LangGraph supervisor graph."""
    graph = StateGraph(SupervisorState)

    # Add supervisor node
    graph.add_node("supervisor", supervisor_node)

    # Add agent nodes
    for name, fn in AGENT_NODES.items():
        graph.add_node(name, fn)

    # Entry point
    graph.set_entry_point("supervisor")

    # Supervisor routes to agents
    graph.add_conditional_edges(
        "supervisor",
        route_to_agent,
        {name: name for name in AGENT_NODES} | {"end": END},
    )

    # All agents return to supervisor
    for name in AGENT_NODES:
        graph.add_edge(name, "supervisor")

    return graph.compile()

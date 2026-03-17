"""LangGraph supervisor — routes to 8 agent nodes based on pipeline phase."""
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
    current_phase: str  # discovery, analysis, planning, execution, healing, reporting
    iteration: int
    app_url: str | None
    # Agent outputs
    discovery: dict | None            # AutoDiscoveryAgent
    app_knowledge: dict | None        # AppKnowledgeAgent
    test_specs: list[dict] | None     # TestPlannerAgent
    test_results: list[dict] | None   # UITesterAgent
    failures: list[dict] | None       # derived from test_results
    healed_specs: list[dict] | None   # SelfHealerAgent
    report: str | None                # ReporterAgent
    # Counters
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
        discovery=None,
        app_knowledge=None,
        test_specs=None,
        test_results=None,
        failures=None,
        healed_specs=None,
        report=None,
        passed_count=0,
        failed_count=0,
        total_cost=0.0,
        error=None,
    )


# --- Agent wrapper nodes ---

async def supervisor_node(state: SupervisorState) -> SupervisorState:
    """Supervisor decides which agent runs next based on current phase.

    State keys written by each agent:
        AutoDiscoveryAgent.execute   → state["discovery"]
        AppKnowledgeAgent.execute    → state["app_knowledge"]
        TestPlannerAgent.execute     → state["test_specs"]
        UITesterAgent.execute        → state["test_results"]
        SelfHealerAgent (via node)   → state["healed_specs"]
        ReporterAgent.execute        → state["report"]
    """
    phase = state["current_phase"]
    iteration = state["iteration"]

    # Safety valve: prevent infinite loops
    max_iterations = 20
    if iteration >= max_iterations:
        logger.warning("max_iterations_reached", iteration=iteration)
        state["error"] = f"Pipeline exceeded {max_iterations} iterations"
        state["current_phase"] = "reporting"
        state["next_agent"] = "reporter"
        state["iteration"] = iteration + 1
        return state

    if phase == "discovery" and not state.get("discovery"):
        state["next_agent"] = "auto_discovery"
    elif phase == "discovery":
        # Discovery done — move to analysis (app knowledge)
        state["current_phase"] = "analysis"
        state["next_agent"] = "app_knowledge"
    elif phase == "analysis":
        # Analysis done — move to planning
        state["current_phase"] = "planning"
        state["next_agent"] = "test_planner"
    elif phase == "planning" and state.get("test_specs"):
        # Specs generated — move to execution
        state["current_phase"] = "execution"
        state["next_agent"] = "ui_tester"
    elif phase == "planning":
        # Planner hasn't produced specs yet — advance to execution anyway
        # (test_specs may be empty [] after fallback)
        state["current_phase"] = "execution"
        state["next_agent"] = "ui_tester"
    elif phase == "execution" and state.get("test_results") is not None:
        # Tests ran — check for failures
        failures = _extract_failures(state)
        if failures:
            state["failures"] = failures
            state["current_phase"] = "healing"
            state["next_agent"] = "self_healer"
        else:
            state["current_phase"] = "reporting"
            state["next_agent"] = "reporter"
    elif phase == "execution":
        state["next_agent"] = "ui_tester"
    elif phase == "healing":
        state["current_phase"] = "reporting"
        state["next_agent"] = "reporter"
    elif phase == "reporting":
        state["task_complete"] = True
        state["next_agent"] = None
    else:
        # Catch-all: go to reporting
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


def _extract_failures(state: SupervisorState) -> list[dict]:
    """Pull failed tests from test_results, counting passed/failed."""
    results = state.get("test_results", [])
    failures: list[dict] = []
    passed = 0
    failed = 0

    for r in results:
        status = r.status if hasattr(r, "status") else r.get("status", "")
        status_str = status.value if hasattr(status, "value") else str(status)
        if status_str == "failed":
            failed += 1
            failures.append(r if isinstance(r, dict) else r.to_dict())
        else:
            passed += 1

    state["passed_count"] = passed
    state["failed_count"] = failed
    return failures


async def auto_discovery_node(state: SupervisorState) -> SupervisorState:
    """Run AutoDiscoveryAgent."""
    from src.agents import AutoDiscoveryAgent
    agent = AutoDiscoveryAgent()
    return await agent.execute(state)


async def app_knowledge_node(state: SupervisorState) -> SupervisorState:
    """Run AppKnowledgeAgent."""
    from src.agents import AppKnowledgeAgent
    agent = AppKnowledgeAgent()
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
    """Run UITesterAgent and convert results to dicts for downstream nodes."""
    from src.agents import UITesterAgent
    agent = UITesterAgent()
    state = await agent.execute(state)

    # Normalize test_results to dicts so they survive LangGraph serialization
    raw = state.get("test_results", [])
    state["test_results"] = [
        r.to_dict() if hasattr(r, "to_dict") else r for r in raw
    ]
    return state


async def api_tester_node(state: SupervisorState) -> SupervisorState:
    """Run APITesterAgent."""
    from src.agents import APITesterAgent
    agent = APITesterAgent()
    return await agent.execute(state)


async def self_healer_node(state: SupervisorState) -> SupervisorState:
    """Run SelfHealerAgent over each failure.

    The healer expects individual ``spec`` + ``result`` pairs.  We match
    failures back to their test specs and heal one-by-one.
    """
    from src.agents import SelfHealerAgent
    from src.storage.models import TestSpec, TestResult, TestStatus

    agent = SelfHealerAgent()
    failures = state.get("failures", [])
    specs = state.get("test_specs", [])

    # Build lookup: test_id → spec dict
    spec_map = {s.get("id") or s.get("name"): s for s in specs}

    healed: list[dict] = []
    for fail in failures:
        test_id = fail.get("test_id") or fail.get("id", "")
        spec_data = spec_map.get(test_id)
        if not spec_data:
            continue

        spec = TestSpec.from_dict(spec_data)
        result = TestResult(
            test_id=test_id,
            status=TestStatus.FAILED,
            error_message=fail.get("error_message", ""),
        )

        fixed = await agent.heal(spec, result)
        if fixed:
            healed.append(fixed.to_dict())

    state["healed_specs"] = healed
    logger.info("healing_complete", healed=len(healed), failures=len(failures))
    return state


async def reporter_node(state: SupervisorState) -> SupervisorState:
    """Run ReporterAgent."""
    from src.agents import ReporterAgent
    agent = ReporterAgent()
    return await agent.execute(state)


# --- Graph construction ---

AGENT_NODES = {
    "auto_discovery": auto_discovery_node,
    "app_knowledge": app_knowledge_node,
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

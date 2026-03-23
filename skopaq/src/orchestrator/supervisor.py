"""LangGraph supervisor — routes to agent nodes based on pipeline phase.

Agents that are independent run in parallel via ``asyncio.gather``:
- After discovery: AppKnowledge + TestPlanner run concurrently
- Test execution: up to 4 Selenium sessions in parallel (UITesterAgent)
- Self-healing: up to 4 diagnoses in parallel (SelfHealerAgent)

Resilience:
- Every agent node is wrapped with a timeout + try/except via ``_safe_node``
- Parallel tasks (gather) use per-task ``asyncio.wait_for`` timeouts
- If an agent fails or times out, the pipeline degrades gracefully
  (skips that phase, continues with partial data)
"""
from __future__ import annotations

import asyncio
import copy
from typing import Annotated, TypedDict

from langgraph.graph import StateGraph, END
from langgraph.graph.message import add_messages

import structlog

logger = structlog.get_logger()

# ---------------------------------------------------------------------------
# Phase timeouts (seconds) — how long each agent node is allowed to run
# ---------------------------------------------------------------------------

PHASE_TIMEOUTS: dict[str, float] = {
    "auth": 120,
    "auto_discovery": 300,
    "analyze_and_plan": 300,
    "app_knowledge": 180,
    "test_planner": 120,
    "nlp_test_creator": 120,
    "ui_tester": 300,
    "api_tester": 300,
    "self_healer": 180,
    "reporter": 120,
    "deep_exploration": 600,
    "workflow_synthesis": 180,
    "feedback": 30,
}

# Per-task timeout for items inside parallel gather operations
TASK_TIMEOUT: float = 90.0


class SupervisorState(TypedDict):
    """State for the Skopaq supervisor graph."""
    messages: Annotated[list, add_messages]
    next_agent: str | None
    task_complete: bool
    results: dict
    current_phase: str  # discovery, auth, analysis, planning, execution, healing, reporting
    iteration: int
    app_url: str | None
    run_id: str | None
    # Auth
    auth_config: dict | None          # AuthAgent — credentials + storage_state
    auth_detected: bool               # True if discovery found a login page
    login_url: str | None             # URL of detected login page
    needs_auth_input: bool            # HITL flag — pipeline pauses for user credentials
    # Agent outputs
    discovery: dict | None            # AutoDiscoveryAgent
    app_knowledge: dict | None        # AppKnowledgeAgent
    test_specs: list[dict] | None     # TestPlannerAgent
    test_results: list[dict] | None   # UITesterAgent
    failures: list[dict] | None       # derived from test_results
    healed_specs: list[dict] | None   # SelfHealerAgent
    report: str | None                # ReporterAgent (structured report dict)
    # Deep Discovery
    exploration_graph: dict | None     # serialized ExplorationGraph
    interaction_mode: str              # "interactive" | "autonomous"
    # Agent processing trace — visible in reports
    agent_log: list[dict] | None      # [{agent_name, phase, status, cost_usd, duration_seconds, detail}]
    # Counters
    passed_count: int
    failed_count: int
    total_cost: float
    error: str | None


def create_initial_state(
    app_url: str,
    auth_config: dict | None = None,
) -> SupervisorState:
    """Factory for initial supervisor state.

    Args:
        app_url: Target application URL.
        auth_config: Optional auth configuration dict.  When provided, the
            pipeline will authenticate before deep discovery and testing.
    """
    return SupervisorState(
        messages=[],
        next_agent="auto_discovery",
        task_complete=False,
        results={},
        current_phase="discovery",
        iteration=0,
        app_url=app_url,
        run_id=None,
        auth_config=auth_config,
        auth_detected=False,
        login_url=None,
        needs_auth_input=False,
        exploration_graph=None,
        interaction_mode="autonomous",
        discovery=None,
        app_knowledge=None,
        test_specs=None,
        test_results=None,
        failures=None,
        healed_specs=None,
        report=None,
        agent_log=[],
        passed_count=0,
        failed_count=0,
        total_cost=0.0,
        error=None,
    )


# ---------------------------------------------------------------------------
# Resilience helpers
# ---------------------------------------------------------------------------


async def _safe_node(
    name: str,
    coro,
    state: SupervisorState,
    *,
    timeout: float | None = None,
    skip_on_failure: bool = True,
) -> SupervisorState:
    """Execute an agent coroutine with timeout + error handling.

    If the agent times out or throws, the pipeline continues gracefully:
    - The error is logged and stored in ``state["error"]``
    - The state is returned as-is so the supervisor can route to the next phase

    Args:
        name: Agent name (for logging).
        coro: The awaitable to execute.
        state: Current supervisor state (returned on failure).
        timeout: Max seconds to wait. Defaults to ``PHASE_TIMEOUTS[name]``.
        skip_on_failure: If True, return state as-is on error (graceful skip).
            If False, re-raise the exception.
    """
    deadline = timeout or PHASE_TIMEOUTS.get(name, 180)
    try:
        return await asyncio.wait_for(coro, timeout=deadline)
    except asyncio.TimeoutError:
        msg = f"{name} timed out after {deadline}s"
        logger.error("agent_timeout", agent=name, timeout=deadline)
        if skip_on_failure:
            state["error"] = msg
            return state
        raise
    except Exception as exc:
        msg = f"{name} failed: {exc}"
        logger.error("agent_error", agent=name, error=str(exc), exc_info=True)
        if skip_on_failure:
            state["error"] = msg
            return state
        raise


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
        # Discovery done — check if auth was detected
        discovery = state.get("discovery", {})
        auth = state.get("auth_config")
        has_auth_config = auth and auth.get("auth_type", "none") != "none"

        if discovery.get("auth_detected") and not has_auth_config:
            # Auth required but no credentials — pause for HITL
            login_url = discovery.get("login_url", "")
            state["auth_detected"] = True
            state["login_url"] = login_url
            state["needs_auth_input"] = True
            state["task_complete"] = True  # pause the graph
            state["next_agent"] = None
            logger.info(
                "auth_required_hitl_pause",
                login_url=login_url,
                message="Authentication detected — waiting for user credentials",
            )
        elif has_auth_config and not auth.get("storage_state"):
            state["current_phase"] = "auth"
            state["next_agent"] = "auth"
        elif state.get("exploration_graph"):
            # If exploration_graph exists, route to deep exploration
            state["current_phase"] = "deep_exploration"
            state["next_agent"] = "deep_exploration"
        else:
            # Run AppKnowledge + TestPlanner in parallel
            state["current_phase"] = "analysis_and_planning"
            state["next_agent"] = "analyze_and_plan"
    elif phase == "auth":
        # Auth done — run AppKnowledge + TestPlanner in parallel
        state["current_phase"] = "analysis_and_planning"
        state["next_agent"] = "analyze_and_plan"
    elif phase == "analysis_and_planning":
        # Both done — move to execution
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
    elif phase == "deep_exploration":
        state["current_phase"] = "workflow_synthesis"
        state["next_agent"] = "workflow_synthesis"
    elif phase == "workflow_synthesis":
        state["current_phase"] = "execution"
        state["next_agent"] = "ui_tester"
    elif phase == "healing":
        state["current_phase"] = "reporting"
        state["next_agent"] = "reporter"
    elif phase == "reporting":
        if state.get("exploration_graph"):
            state["current_phase"] = "feedback"
            state["next_agent"] = "feedback"
        else:
            state["task_complete"] = True
            state["next_agent"] = None
    elif phase == "feedback":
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
    # Update dashboard snapshot
    from src.dashboard.state import update_from_supervisor_state
    update_from_supervisor_state(state)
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


def _describe_fix(original: "TestSpec", healed: "TestSpec") -> str:
    """Compare original and healed specs to describe what changed."""
    changes: list[str] = []

    # Compare steps
    orig_steps = original.steps
    heal_steps = healed.steps
    if len(heal_steps) != len(orig_steps):
        changes.append(f"Steps changed: {len(orig_steps)} → {len(heal_steps)}")
    else:
        for j, (a, b) in enumerate(zip(orig_steps, heal_steps)):
            if a.target != b.target:
                changes.append(f"Step {j+1} selector: '{a.target}' → '{b.target}'")
            if a.action != b.action:
                changes.append(f"Step {j+1} action: '{a.action}' → '{b.action}'")
            if a.value != b.value:
                changes.append(f"Step {j+1} value changed")
            if a.timeout != b.timeout:
                changes.append(f"Step {j+1} timeout: {a.timeout} → {b.timeout}ms")

    # Compare assertions
    orig_asserts = original.assertions
    heal_asserts = healed.assertions
    if len(heal_asserts) != len(orig_asserts):
        changes.append(f"Assertions changed: {len(orig_asserts)} → {len(heal_asserts)}")
    else:
        for j, (a, b) in enumerate(zip(orig_asserts, heal_asserts)):
            if a.target != b.target:
                changes.append(f"Assertion {j+1} target: '{a.target}' → '{b.target}'")
            if a.expected != b.expected:
                changes.append(f"Assertion {j+1} expected: '{a.expected}' → '{b.expected}'")

    return "; ".join(changes) if changes else "Spec modified (details unavailable)"


def _track_agent(agent_name: str, agent, state: SupervisorState, *, detail: str = ""):
    """Update dashboard and agent_log with agent cost + timing after execution."""
    from src.dashboard.state import get_snapshot, AgentMetrics

    snap = get_snapshot()
    # Cost lives on agent.ai (AIClient instance)
    ai = getattr(agent, "ai", None)
    cost = getattr(ai, "_cumulative_cost", 0.0) if ai else 0.0
    state["total_cost"] = state.get("total_cost", 0.0) + cost
    snap.agents.append(AgentMetrics(
        agent_name=agent_name,
        cost_usd=cost,
        status="completed",
    ))

    # Append to agent_log for structured reports
    log = state.get("agent_log")
    if log is None:
        log = []
        state["agent_log"] = log

    # Capture AI usage metrics from the agent's AIClient
    ai_metrics: dict = {}
    if ai:
        ai_metrics = {
            "model": getattr(ai, "model", ""),
            "input_tokens": getattr(ai, "total_input_tokens", 0),
            "output_tokens": getattr(ai, "total_output_tokens", 0),
        }

    log.append({
        "agent_name": agent_name,
        "phase": state.get("current_phase", ""),
        "status": "completed",
        "cost_usd": cost,
        "detail": detail,
        **ai_metrics,
    })


async def auth_node(state: SupervisorState) -> SupervisorState:
    """Run AuthAgent to authenticate before deeper testing."""
    async def _run(s):
        from src.agents import AuthAgent
        agent = AuthAgent()
        s = await agent.execute(s)
        _track_agent("AuthAgent", agent, s)
        return s
    return await _safe_node("auth", _run(state), state)


async def auto_discovery_node(state: SupervisorState) -> SupervisorState:
    """Run AutoDiscoveryAgent."""
    async def _run(s):
        from src.agents import AutoDiscoveryAgent
        agent = AutoDiscoveryAgent()
        s = await agent.execute(s)
        # Propagate auth detection from discovery result into state
        discovery = s.get("discovery", {})
        if discovery.get("auth_detected"):
            s["auth_detected"] = True
            s["login_url"] = discovery.get("login_url", "")
        pages = len(discovery.get("pages", []))
        flows = len(discovery.get("flows", []))
        _track_agent("AutoDiscoveryAgent", agent, s,
                      detail=f"Crawled {pages} pages, found {flows} flows")
        return s
    return await _safe_node("auto_discovery", _run(state), state)


async def app_knowledge_node(state: SupervisorState) -> SupervisorState:
    """Run AppKnowledgeAgent."""
    async def _run(s):
        from src.agents import AppKnowledgeAgent
        agent = AppKnowledgeAgent()
        s = await agent.execute(s)
        _track_agent("AppKnowledgeAgent", agent, s)
        return s
    return await _safe_node("app_knowledge", _run(state), state)


async def test_planner_node(state: SupervisorState) -> SupervisorState:
    """Run TestPlannerAgent."""
    async def _run(s):
        from src.agents import TestPlannerAgent
        agent = TestPlannerAgent()
        s = await agent.execute(s)
        _track_agent("TestPlannerAgent", agent, s)
        return s
    return await _safe_node("test_planner", _run(state), state)


async def analyze_and_plan_node(state: SupervisorState) -> SupervisorState:
    """Run AppKnowledgeAgent + TestPlannerAgent in parallel with timeouts.

    Both agents only read from ``state["discovery"]`` and write to
    separate keys (``app_knowledge`` and ``test_specs``), so they're
    fully independent and safe to run concurrently.

    If one agent times out / fails, the other's results are still used.
    """
    from src.agents import AppKnowledgeAgent, TestPlannerAgent

    ak_agent = AppKnowledgeAgent()
    tp_agent = TestPlannerAgent()

    # Shallow copy so each agent writes to its own dict without races
    ak_state = copy.copy(state)
    tp_state = copy.copy(state)

    # Run both with individual timeouts — one failure doesn't kill the other
    ak_result, tp_result = await asyncio.gather(
        _safe_node("app_knowledge", ak_agent.execute(ak_state), ak_state),
        _safe_node("test_planner", tp_agent.execute(tp_state), tp_state),
    )

    # Merge results back (may be None if agent failed)
    state["app_knowledge"] = ak_result.get("app_knowledge")
    state["test_specs"] = tp_result.get("test_specs")

    specs_count = len(state.get("test_specs") or [])
    _track_agent("AppKnowledgeAgent", ak_agent, state,
                  detail="Analyzed app structure and behavior")
    _track_agent("TestPlannerAgent", tp_agent, state,
                  detail=f"Generated {specs_count} test specifications")
    logger.info(
        "parallel_agents_complete",
        agents=["AppKnowledgeAgent", "TestPlannerAgent"],
        specs=len(state.get("test_specs") or []),
    )
    return state


async def nlp_test_creator_node(state: SupervisorState) -> SupervisorState:
    """Run NLPTestCreator."""
    async def _run(s):
        from src.agents import NLPTestCreator
        agent = NLPTestCreator()
        s = await agent.execute(s)
        _track_agent("NLPTestCreator", agent, s)
        return s
    return await _safe_node("nlp_test_creator", _run(state), state)


async def ui_tester_node(state: SupervisorState) -> SupervisorState:
    """Run UITesterAgent with timeout, convert results to dicts."""
    async def _run(s):
        from src.agents import UITesterAgent
        agent = UITesterAgent()
        s = await agent.execute(s)
        # Normalize test_results to dicts so they survive LangGraph serialization
        raw = s.get("test_results", [])
        s["test_results"] = [
            r.to_dict() if hasattr(r, "to_dict") else r for r in raw
        ]
        results_count = len(s.get("test_results") or [])
        _track_agent("UITesterAgent", agent, s,
                      detail=f"Executed {results_count} tests via Playwright")
        return s
    result = await _safe_node("ui_tester", _run(state), state)
    # Ensure test_results is always set — prevents supervisor infinite loop
    # when UITester fails/times out and returns state without test_results
    if result.get("test_results") is None:
        result["test_results"] = []
    return result


async def api_tester_node(state: SupervisorState) -> SupervisorState:
    """Run APITesterAgent."""
    async def _run(s):
        from src.agents import APITesterAgent
        agent = APITesterAgent()
        s = await agent.execute(s)
        _track_agent("APITesterAgent", agent, s)
        return s
    return await _safe_node("api_tester", _run(state), state)


async def self_healer_node(state: SupervisorState) -> SupervisorState:
    """Run SelfHealerAgent over each failure — up to 4 in parallel.

    Each individual heal task has a ``TASK_TIMEOUT`` deadline.  If one
    heal hangs, only that task is cancelled — others complete normally.
    """
    from src.agents import SelfHealerAgent
    from src.storage.models import TestSpec, TestResult, TestStatus

    agent = SelfHealerAgent()
    failures = state.get("failures", [])
    specs = state.get("test_specs", [])

    # Build lookup: test_id → spec dict
    spec_map = {s.get("id") or s.get("name"): s for s in specs}

    # Prepare heal tasks
    semaphore = asyncio.Semaphore(4)

    async def _heal_one(fail: dict) -> dict | None:
        test_id = fail.get("test_id") or fail.get("id", "")
        spec_data = spec_map.get(test_id)
        if not spec_data:
            return None
        spec = TestSpec.from_dict(spec_data)
        error_msg = fail.get("error_message", "")
        result = TestResult(
            test_id=test_id,
            status=TestStatus.FAILED,
            error_message=error_msg,
        )
        async with semaphore:
            # Per-task timeout — prevents one stuck heal from blocking all slots
            healed_spec = await asyncio.wait_for(
                agent.heal(spec, result),
                timeout=TASK_TIMEOUT,
            )
            if healed_spec is None:
                return None
            # Return a healing record (not just the spec) for reports
            return {
                "test_id": test_id,
                "test_name": spec.name,
                "error_message": error_msg,
                "fix_applied": _describe_fix(spec, healed_spec),
                "success": True,
                "healed_spec": healed_spec.to_dict(),
            }

    results = await asyncio.gather(
        *[_heal_one(f) for f in failures],
        return_exceptions=True,
    )

    healed: list[dict] = []
    for i, r in enumerate(results):
        if isinstance(r, asyncio.TimeoutError):
            fail_id = failures[i].get("test_id", "?") if i < len(failures) else "?"
            logger.warning("heal_task_timeout", test_id=fail_id, timeout=TASK_TIMEOUT)
        elif isinstance(r, Exception):
            logger.warning("heal_task_error", error=str(r))
        elif r is not None:
            healed.append(r)

    state["healed_specs"] = healed
    logger.info("healing_complete", healed=len(healed), failures=len(failures))
    _track_agent("SelfHealerAgent", agent, state,
                  detail=f"Healed {len(healed)}/{len(failures)} failed tests")
    return state


async def reporter_node(state: SupervisorState) -> SupervisorState:
    """Run ReporterAgent."""
    async def _run(s):
        from src.agents import ReporterAgent
        agent = ReporterAgent()
        s = await agent.execute(s)
        _track_agent("ReporterAgent", agent, s)
        return s
    return await _safe_node("reporter", _run(state), state)


async def deep_exploration_node(state: SupervisorState) -> SupervisorState:
    """Run DeepExplorerAgent."""
    async def _run(s):
        from src.agents.deep_explorer import DeepExplorerAgent
        agent = DeepExplorerAgent()
        s = await agent.execute(s)
        _track_agent("DeepExplorerAgent", agent, s, detail="Deep element exploration")
        return s
    return await _safe_node("deep_exploration", _run(state), state)


async def workflow_synthesis_node(state: SupervisorState) -> SupervisorState:
    """Run WorkflowSynthesizer.

    If the synthesizer produces no test specs (e.g. single-page app with no
    graph edges, or synthesizer errors out), fall back to the test specs that
    AutoDiscovery generated during the discovery phase.
    """
    async def _run(s):
        from src.agents.workflow_synthesizer import WorkflowSynthesizer
        agent = WorkflowSynthesizer()
        s = await agent.execute(s)
        specs_count = len(s.get("test_specs") or [])
        _track_agent("WorkflowSynthesizer", agent, s,
                      detail=f"Synthesized {specs_count} test specs from graph")
        return s

    result = await _safe_node("workflow_synthesis", _run(state), state)

    # Fallback AFTER _safe_node — runs even if synthesizer errored out
    specs_count = len(result.get("test_specs") or [])
    if specs_count == 0:
        discovery = result.get("discovery") or {}
        # AutoDiscovery stores generated tests under "test_suggestions"
        discovery_tests = discovery.get("test_suggestions") or []
        if discovery_tests:
            result["test_specs"] = discovery_tests
            specs_count = len(discovery_tests)
            logger.info("workflow_synthesis_fallback",
                        source="discovery.test_suggestions", specs=specs_count)

    return result


async def feedback_node(state: SupervisorState) -> SupervisorState:
    """Run FeedbackProcessor — no LLM, updates graph with results."""
    from src.discovery.feedback import FeedbackProcessor
    from src.discovery.graph import ExplorationGraph

    graph_data = state.get("exploration_graph")
    if not graph_data:
        return state

    graph = ExplorationGraph.from_dict(graph_data)
    fp = FeedbackProcessor()
    fp.annotate(graph, state.get("test_results") or [], state.get("healed_specs") or [])
    fp.compute_reliability(graph)
    state["exploration_graph"] = graph.to_dict()

    return state


# --- Graph construction ---

AGENT_NODES = {
    "auth": auth_node,
    "auto_discovery": auto_discovery_node,
    "analyze_and_plan": analyze_and_plan_node,
    "app_knowledge": app_knowledge_node,
    "test_planner": test_planner_node,
    "nlp_test_creator": nlp_test_creator_node,
    "ui_tester": ui_tester_node,
    "api_tester": api_tester_node,
    "self_healer": self_healer_node,
    "reporter": reporter_node,
    "deep_exploration": deep_exploration_node,
    "workflow_synthesis": workflow_synthesis_node,
    "feedback": feedback_node,
}


def route_to_agent(state: SupervisorState) -> str:
    """Conditional edge — route to named agent or END."""
    next_agent = state.get("next_agent")
    if state.get("task_complete") or next_agent is None:
        return "end"
    return next_agent


def create_supervisor_graph(checkpointer=None):
    """Build and compile the LangGraph supervisor graph.

    Args:
        checkpointer: Optional LangGraph checkpointer (e.g. AsyncPostgresSaver)
            for durable execution and ``skopaq resume`` support.
    """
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

    return graph.compile(checkpointer=checkpointer)

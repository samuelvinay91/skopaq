"""Structured data models for pipeline reports.

All report data is assembled from SupervisorState without any LLM calls —
reports are deterministic, fast, and free.
"""
from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


class Verdict(StrEnum):
    """Overall pipeline verdict."""
    PASSED = "passed"
    FAILED = "failed"
    PARTIAL = "partial"  # some failures healed


# ---------------------------------------------------------------------------
# Section models
# ---------------------------------------------------------------------------


@dataclass
class ExecutiveSummary:
    """Top-level numbers for the run."""
    app_url: str = ""
    run_id: str = ""
    verdict: Verdict = Verdict.PASSED
    total_tests: int = 0
    passed: int = 0
    failed: int = 0
    healed: int = 0
    skipped: int = 0
    pass_rate: float = 0.0
    duration_seconds: float = 0.0
    total_cost_usd: float = 0.0
    started_at: str = ""
    completed_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "app_url": self.app_url,
            "run_id": self.run_id,
            "verdict": str(self.verdict),
            "total_tests": self.total_tests,
            "passed": self.passed,
            "failed": self.failed,
            "healed": self.healed,
            "skipped": self.skipped,
            "pass_rate": round(self.pass_rate, 2),
            "duration_seconds": round(self.duration_seconds, 2),
            "total_cost_usd": round(self.total_cost_usd, 4),
            "started_at": self.started_at,
            "completed_at": self.completed_at,
        }


@dataclass
class DiscoverySummary:
    """What was found during app crawling."""
    pages_crawled: int = 0
    flows_detected: int = 0
    auth_detected: bool = False
    login_url: str = ""
    pages: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pages_crawled": self.pages_crawled,
            "flows_detected": self.flows_detected,
            "auth_detected": self.auth_detected,
            "login_url": self.login_url,
            "pages": self.pages,
        }


@dataclass
class TestStepDetail:
    """A single step in a test scenario (for report display)."""
    action: str = ""
    target: str = ""
    value: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"action": self.action, "target": self.target}
        if self.value:
            d["value"] = self.value
        return d


@dataclass
class TestAssertionDetail:
    """A single assertion in a test scenario (for report display)."""
    type: str = ""
    target: str | None = None
    expected: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "target": self.target, "expected": self.expected}


@dataclass
class TestResultDetail:
    """Per-test result with scenario steps, assertions, timing, and screenshot."""
    test_id: str = ""
    test_name: str = ""
    description: str = ""
    status: str = "pending"
    duration_seconds: float = 0.0
    steps_passed: int = 0
    steps_failed: int = 0
    error_message: str | None = None
    screenshot_b64: str | None = None  # base64 PNG
    # Full test scenario
    steps: list[TestStepDetail] = field(default_factory=list)
    assertions: list[TestAssertionDetail] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "test_id": self.test_id,
            "test_name": self.test_name,
            "description": self.description,
            "status": self.status,
            "duration_seconds": round(self.duration_seconds, 3),
            "steps_passed": self.steps_passed,
            "steps_failed": self.steps_failed,
            "error_message": self.error_message,
            "steps": [s.to_dict() for s in self.steps],
            "assertions": [a.to_dict() for a in self.assertions],
            "tags": self.tags,
        }
        if self.screenshot_b64:
            d["screenshot_b64"] = self.screenshot_b64
        return d


@dataclass
class HealingEntry:
    """Record of a self-healing attempt."""
    test_id: str = ""
    test_name: str = ""
    error_message: str = ""
    fix_applied: str = ""
    success: bool = False
    attempt: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "test_id": self.test_id,
            "test_name": self.test_name,
            "error_message": self.error_message,
            "fix_applied": self.fix_applied,
            "success": self.success,
            "attempt": self.attempt,
        }


@dataclass
class AgentTraceEntry:
    """Single entry in the agent processing log."""
    agent_name: str = ""
    phase: str = ""
    status: str = "completed"  # completed, failed, timed_out, skipped
    cost_usd: float = 0.0
    duration_seconds: float = 0.0
    detail: str = ""  # brief description of what the agent did
    # AI usage metrics
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "agent_name": self.agent_name,
            "phase": self.phase,
            "status": self.status,
            "cost_usd": round(self.cost_usd, 4),
            "duration_seconds": round(self.duration_seconds, 2),
            "detail": self.detail,
        }
        if self.model:
            d["model"] = self.model
        if self.input_tokens or self.output_tokens:
            d["input_tokens"] = self.input_tokens
            d["output_tokens"] = self.output_tokens
        return d


@dataclass
class CostBreakdown:
    """Per-agent cost tracking."""
    agent_costs: dict[str, float] = field(default_factory=dict)
    total_usd: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_costs": {k: round(v, 4) for k, v in self.agent_costs.items()},
            "total_usd": round(self.total_usd, 4),
        }


# ---------------------------------------------------------------------------
# Top-level report
# ---------------------------------------------------------------------------


@dataclass
class PipelineReport:
    """Complete structured report for one pipeline run.

    Built from SupervisorState — no LLM calls needed.
    """
    report_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    version: str = "1.0"
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    summary: ExecutiveSummary = field(default_factory=ExecutiveSummary)
    discovery: DiscoverySummary = field(default_factory=DiscoverySummary)
    test_results: list[TestResultDetail] = field(default_factory=list)
    healing: list[HealingEntry] = field(default_factory=list)
    agent_trace: list[AgentTraceEntry] = field(default_factory=list)
    cost: CostBreakdown = field(default_factory=CostBreakdown)
    exploration_graph: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "version": self.version,
            "generated_at": self.generated_at,
            "summary": self.summary.to_dict(),
            "discovery": self.discovery.to_dict(),
            "test_results": [r.to_dict() for r in self.test_results],
            "healing": [h.to_dict() for h in self.healing],
            "agent_trace": [a.to_dict() for a in self.agent_trace],
            "cost": self.cost.to_dict(),
            "exploration_graph": self.exploration_graph,
        }

    @classmethod
    def from_supervisor_state(cls, state: dict) -> PipelineReport:
        """Build a PipelineReport from the final SupervisorState dict.

        This is the primary constructor — called by the ReporterAgent
        and the CLI after the pipeline finishes.
        """
        report = cls()

        # --- Executive Summary ---
        passed = state.get("passed_count", 0)
        failed = state.get("failed_count", 0)
        healed_specs = state.get("healed_specs") or []
        healed_count = len(healed_specs)
        total = passed + failed

        if failed == 0:
            verdict = Verdict.PASSED
        elif healed_count > 0 and healed_count >= failed:
            verdict = Verdict.PARTIAL
        else:
            verdict = Verdict.FAILED

        pass_rate = (passed / total * 100) if total > 0 else 0.0

        report.summary = ExecutiveSummary(
            app_url=state.get("app_url", ""),
            run_id=state.get("run_id", ""),
            verdict=verdict,
            total_tests=total,
            passed=passed,
            failed=failed,
            healed=healed_count,
            pass_rate=pass_rate,
            total_cost_usd=state.get("total_cost", 0.0),
        )

        # --- Discovery ---
        disc = state.get("discovery") or {}
        if disc:
            pages = disc.get("pages", [])
            report.discovery = DiscoverySummary(
                pages_crawled=disc.get("total_pages_crawled", len(pages)),
                flows_detected=len(disc.get("flows", [])),
                auth_detected=disc.get("auth_detected", False),
                login_url=disc.get("login_url", ""),
                pages=[
                    {"url": p.get("url", ""), "title": p.get("title", "")}
                    for p in pages
                ],
            )

        # --- Test Results ---
        specs = state.get("test_specs") or []
        spec_map = {s.get("id", ""): s for s in specs}
        spec_names = {s.get("id", ""): s.get("name", "") for s in specs}

        for r in state.get("test_results") or []:
            test_id = r.get("test_id", "") if isinstance(r, dict) else getattr(r, "test_id", "")
            status = r.get("status", "") if isinstance(r, dict) else str(getattr(r, "status", ""))

            # Screenshot: bytes → base64
            screenshot_b64 = None
            raw_ss = r.get("screenshot") if isinstance(r, dict) else getattr(r, "screenshot", None)
            if isinstance(raw_ss, bytes):
                screenshot_b64 = base64.b64encode(raw_ss).decode()
            elif isinstance(raw_ss, str) and raw_ss:
                screenshot_b64 = raw_ss  # already base64

            # Pull scenario (steps + assertions) from the matching test spec
            spec = spec_map.get(test_id, {})
            steps = [
                TestStepDetail(
                    action=str(st.get("action", "")),
                    target=str(st.get("target", "")),
                    value=str(st["value"]) if st.get("value") is not None else None,
                )
                for st in (spec.get("steps") or [])
            ]
            assertions = [
                TestAssertionDetail(
                    type=str(a.get("type", "")),
                    target=str(a["target"]) if a.get("target") is not None else None,
                    expected=str(a["expected"]) if a.get("expected") is not None else None,
                )
                for a in (spec.get("assertions") or [])
            ]

            detail = TestResultDetail(
                test_id=test_id,
                test_name=spec_names.get(test_id, test_id),
                description=spec.get("description", ""),
                status=str(status),
                duration_seconds=_get(r, "duration_seconds", 0.0),
                steps_passed=_get(r, "steps_passed", 0),
                steps_failed=_get(r, "steps_failed", 0),
                error_message=_get(r, "error_message", None),
                screenshot_b64=screenshot_b64,
                steps=steps,
                assertions=assertions,
                tags=spec.get("tags", []),
            )
            report.test_results.append(detail)

        # --- Healing ---
        for h in healed_specs:
            # Support both new format (healing record) and old format (TestSpec dict)
            test_id = h.get("test_id") or h.get("id", "")
            entry = HealingEntry(
                test_id=test_id,
                test_name=h.get("test_name") or spec_names.get(test_id, test_id),
                error_message=h.get("error_message", ""),
                fix_applied=h.get("fix_applied", ""),
                success=h.get("success", True),  # if it's in healed_specs, it succeeded
                attempt=h.get("attempt", 1),
            )
            report.healing.append(entry)

        # --- Agent Trace ---
        for entry in state.get("agent_log") or []:
            report.agent_trace.append(AgentTraceEntry(
                agent_name=entry.get("agent_name", ""),
                phase=entry.get("phase", ""),
                status=entry.get("status", "completed"),
                cost_usd=entry.get("cost_usd", 0.0),
                duration_seconds=entry.get("duration_seconds", 0.0),
                detail=entry.get("detail", ""),
                model=entry.get("model", ""),
                input_tokens=entry.get("input_tokens", 0),
                output_tokens=entry.get("output_tokens", 0),
            ))

        # --- Cost Breakdown ---
        agent_costs: dict[str, float] = {}
        for entry in report.agent_trace:
            if entry.cost_usd > 0:
                agent_costs[entry.agent_name] = (
                    agent_costs.get(entry.agent_name, 0.0) + entry.cost_usd
                )
        report.cost = CostBreakdown(
            agent_costs=agent_costs,
            total_usd=state.get("total_cost", 0.0),
        )

        # --- Exploration Graph (App Map) ---
        report.exploration_graph = state.get("exploration_graph")

        return report


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """Get a value from a dict or dataclass attribute."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)
